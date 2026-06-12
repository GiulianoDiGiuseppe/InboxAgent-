import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
import utils  # sets up sys.path for pipeline imports

st.header("🔮 ChromaDB Browser")
st.caption("Browse and search the 4 vector collections used for RAG.")

if st.button("🔄 Refresh"):
    st.rerun()

COLLECTION_META = {
    "received_emails":  {"icon": "📥", "desc": "All incoming emails indexed on arrival — search + thread history."},
    "sent_emails":      {"icon": "📤", "desc": "Emails sent by the user — style RAG source."},
    "resolved_threads": {"icon": "🧵", "desc": "Received + reply pairs — context RAG source."},
    "facts":            {"icon": "💡", "desc": "Facts extracted about contacts and preferences."},
    "completed_tasks":  {"icon": "✅", "desc": "Completed tasks archive."},
}

try:
    from memory.chroma_init import get_chroma_client, COLLECTIONS

    @st.cache_resource
    def _client():
        return get_chroma_client()

    client = _client()

    # ── Collection counts summary ────────────────────────────────────────────
    cols = st.columns(len(COLLECTIONS))
    for col_ui, name in zip(cols, COLLECTIONS):
        try:
            count = client.get_or_create_collection(name).count()
        except Exception:
            count = "?"
        meta = COLLECTION_META[name]
        col_ui.metric(f"{meta['icon']} {name}", count, help=meta["desc"])

    st.divider()

    # ── Semantic search ──────────────────────────────────────────────────────
    st.subheader("🔍 Semantic Search")
    search_col, n_col = st.columns([3, 1])
    query_text = search_col.text_input("Query", placeholder="e.g. meeting proposal budget Q3")
    n_results = n_col.number_input("Top-N", min_value=1, max_value=20, value=5)
    selected_coll = st.selectbox(
        "Collection to search",
        COLLECTIONS,
        format_func=lambda n: f"{COLLECTION_META[n]['icon']} {n}",
    )

    if query_text.strip():
        try:
            from memory.chroma_init import get_collection
            coll = get_collection(selected_coll, client)
            results = coll.query(query_texts=[query_text], n_results=min(n_results, coll.count() or 1))
            docs = results.get("documents", [[]])[0]
            metas = results.get("metadatas", [[]])[0]
            distances = results.get("distances", [[]])[0]
            ids = results.get("ids", [[]])[0]

            if docs:
                for i, (doc, meta, dist, doc_id) in enumerate(zip(docs, metas, distances, ids)):
                    similarity = 1 - dist
                    with st.expander(f"#{i+1}  `{doc_id}`  — similarity {similarity:.3f}", expanded=(i == 0)):
                        st.markdown("**Document**")
                        st.text(doc[:2000] + ("…" if len(doc) > 2000 else ""))
                        if meta:
                            st.markdown("**Metadata**")
                            st.json(meta)
            else:
                st.info("No results found.")
        except Exception as e:
            st.error(f"Search error: {e}")

    st.divider()

    # ── Collection browser ───────────────────────────────────────────────────
    st.subheader("📂 Browse Collection")

    browse_coll = st.selectbox(
        "Collection",
        COLLECTIONS,
        format_func=lambda n: f"{COLLECTION_META[n]['icon']} {n}",
        key="browse_select",
    )

    limit = st.slider("Documents to load", min_value=5, max_value=100, value=20, step=5)

    try:
        raw = client.get_or_create_collection(browse_coll)
        total = raw.count()
        st.caption(f"Total documents in **{browse_coll}**: {total}")

        if total == 0:
            st.info("Collection is empty.")
        else:
            data = raw.get(limit=limit, include=["documents", "metadatas"])
            ids = data.get("ids", [])
            docs = data.get("documents", [])
            metas = data.get("metadatas", [])

            for doc_id, doc, meta in zip(ids, docs, metas):
                with st.expander(f"`{doc_id}`"):
                    st.markdown("**Document**")
                    st.text(doc[:2000] + ("…" if len(doc) > 2000 else ""))
                    if meta:
                        st.markdown("**Metadata**")
                        st.json(meta)
    except Exception as e:
        st.error(f"Error loading collection '{browse_coll}': {e}")

    st.divider()
    st.caption("Data from ChromaDB — cosine similarity, SentenceTransformer embeddings.")

except Exception as e:
    st.error(f"Cannot connect to ChromaDB: {e}")
    st.info("Make sure the ChromaDB container is running (`docker compose up chromadb`).")
