"""Hybrid LlamaIndex code retrieval.

This module indexes repository code into a LlamaIndex VectorStoreIndex (using
offline code embeddings) and a SimpleKeywordTableIndex. Both indexes return
TextNodes carrying exact file path and line numbers for evidence grounding.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from llama_index.core import Settings, SimpleKeywordTableIndex, VectorStoreIndex
from llama_index.core.schema import TextNode

from app.agents.embeddings import CodeHashEmbedding
from app.analyzers.base import AnalysisBundle
from app.ingestion.profile import RepoProfile, is_test_path


CHUNK_LINES = 60
CHUNK_OVERLAP = 12
MAX_NODES = 1200


class RepoCodeIndex:
    """Hybrid vector + keyword index over repository source chunks."""

    def __init__(self, profile: RepoProfile, bundle: AnalysisBundle, llm: object | None = None) -> None:
        """Build LlamaIndex indexes from repository source files."""
        self.profile = profile
        self.nodes: list[TextNode] = []

        # Set global LlamaIndex defaults so components never resolve OpenAI defaults.
        Settings.embed_model = CodeHashEmbedding()
        if llm is not None:
            Settings.llm = llm
        else:
            from llama_index.core.llms import MockLLM
            Settings.llm = MockLLM()

        # Rank files so risk-relevant and non-test files get indexed first when capped.
        file_priority: list[tuple[float, str, object]] = []
        for full_path, rel in profile.source_files:
            findings_in_file = sum(1 for f in bundle.findings if f.file_path == rel)
            high_in_file = sum(1 for f in bundle.findings if f.file_path == rel and f.severity in ("critical", "high"))
            prio = high_in_file * 20.0 + findings_in_file * 2.0 - (15.0 if is_test_path(rel) else 0.0)
            file_priority.append((prio, rel, full_path))
        file_priority.sort(key=lambda t: (-t[0], t[1]))

        node_counter = 0
        indexed_files: set[str] = set()
        for _, rel, full_path in file_priority:
            if node_counter >= MAX_NODES:
                break
            try:
                text = full_path.read_text(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
            except OSError:
                continue
            lines = text.splitlines()
            if not lines:
                continue
            indexed_files.add(rel)
            path_tokens = " ".join(PurePosixPath(rel).with_suffix("").parts)
            step = CHUNK_LINES - CHUNK_OVERLAP
            for start in range(0, len(lines), step):
                end = min(len(lines), start + CHUNK_LINES)
                chunk_text = "\n".join(lines[start:end])
                # Add path tokens to embedding context while keeping content clean.
                node = TextNode(
                    text=chunk_text,
                    id_=f"node-{node_counter}",
                    metadata={
                        "file_path": rel,
                        "start_line": start + 1,
                        "end_line": end,
                        "path_tokens": path_tokens,
                    },
                )
                self.nodes.append(node)
                node_counter += 1
                if end == len(lines) or node_counter >= MAX_NODES:
                    break

        self.vector_index = VectorStoreIndex(nodes=self.nodes, embed_model=Settings.embed_model) if self.nodes else None
        # Max keywords per chunk keeps regex keyword extraction bounded.
        self.keyword_index = (
            SimpleKeywordTableIndex(nodes=self.nodes, max_keywords_per_chunk=24, llm=Settings.llm)
            if self.nodes
            else None
        )
        self.file_set = {rel for _, rel in profile.source_files}
        self.indexed_file_count = len(indexed_files)

    def retrieve(self, query: str, top_k: int = 8) -> list[tuple[str, int, int, str, float]]:
        """Hybrid retrieval returning (file_path, start_line, end_line, text, score)."""
        scores: dict[str, tuple[TextNode, float]] = {}

        if self.vector_index is not None:
            try:
                vec_retriever = self.vector_index.as_retriever(similarity_top_k=top_k * 2)
                for res in vec_retriever.retrieve(query):
                    node = res.node
                    s = float(res.score) if res.score is not None else 0.1
                    if isinstance(node, TextNode) or hasattr(node, "metadata"):
                        scores[node.node_id] = (node, max(s, 0.0))  # type: ignore[arg-type]
            except Exception:
                pass  # Keyword retrieval still provides coverage.

        if self.keyword_index is not None:
            try:
                kw_retriever = self.keyword_index.as_retriever(retriever_mode="simple", similarity_top_k=top_k * 2)
                for res in kw_retriever.retrieve(query):
                    node = res.node
                    s = float(res.score) if res.score is not None else 0.5
                    if node.node_id in scores:
                        old_node, old_s = scores[node.node_id]
                        scores[node.node_id] = (old_node, old_s + 0.6 + min(s, 1.0) * 0.4)
                    else:
                        scores[node.node_id] = (node, 0.55 + min(s, 1.0) * 0.2)
            except Exception:
                pass

        ranked = sorted(scores.values(), key=lambda pair: -pair[1])[:top_k]
        out: list[tuple[str, int, int, str, float]] = []
        for node, score in ranked:
            md = node.metadata or {}
            out.append(
                (
                    str(md.get("file_path", "")),
                    int(md.get("start_line", 1)),
                    int(md.get("end_line", 1)),
                    node.get_content(),
                    score,
                )
            )
        return out

    def read_window(self, file_path: str, line_start: int, line_end: int, pad: int = 4) -> tuple[int, int, str]:
        """Read a bounded real source window with exact line numbers."""
        resolved = self.resolve_file_path(file_path)
        if not resolved:
            return 0, 0, ""
        try:
            text = (self.profile.root / resolved).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return 0, 0, ""
        lines = text.splitlines()
        if not lines:
            return 0, 0, ""
        s = max(1, line_start - pad)
        e = min(len(lines), line_end + pad, s + 55)
        body = "\n".join(lines[s - 1 : e])
        return s, e, body

    def resolve_file_path(self, candidate: str) -> str | None:
        """Map an LLM-returned path string to an exact repo-relative source path."""
        if not candidate:
            return None
        clean = candidate.strip().strip("`'\" ").replace("\\", "/").lstrip("./")
        if clean in self.file_set:
            return clean
        suffix_matches = [f for f in self.file_set if f.endswith("/" + clean)]
        if len(suffix_matches) == 1:
            return suffix_matches[0]
        # Match on basename when unique and same directory fragment exists.
        base = PurePosixPath(clean).name
        if base and len(base) > 2:
            base_matches = [f for f in self.file_set if PurePosixPath(f).name == base]
            if len(base_matches) == 1:
                return base_matches[0]
            parts = [p for p in clean.split("/") if p]
            for m in base_matches:
                if len(parts) >= 2 and f"/{parts[-2]}/" in f"/{m}":
                    return m
        return None
