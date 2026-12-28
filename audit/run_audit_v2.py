"""Fast, complete audit test runner + 15-question accuracy & latency benchmark.
Uses an isolated audit SQLite DB (audit/assistant_test.db) on port 8001.
Tests retrieval speed via in-process rag_service.retrieve() directly AND separately
tests MCP stdio timeout for document_retrieval!
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

AUDIT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AUDIT_DIR.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
SAMPLES_DIR = AUDIT_DIR / "samples"
TEST_DB_PATH = AUDIT_DIR / "assistant_test_v2.db"
TEST_UPLOAD_DIR = AUDIT_DIR / "test_uploads_v2"
QA_FILE = AUDIT_DIR / "qa_v1.jsonl"
RESULTS_FILE = AUDIT_DIR / "results_full.json"

BASE_URL = "http://127.0.0.1:8002"
API = f"{BASE_URL}/api"
PYTHON = sys.executable


def get_process_rss_mb(pid: int) -> dict[str, float]:
    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"$p=Get-Process -Id {pid} -ErrorAction SilentlyContinue; if($p){{Write-Output \"$($p.WorkingSet64),$($p.PeakWorkingSet64)\"}}",
            ],
            text=True,
        ).strip()
        if "," in out:
            ws, peak = out.split(",")
            return {
                "working_set_mb": round(int(ws) / (1024 * 1024), 1),
                "peak_working_set_mb": round(int(peak) / (1024 * 1024), 1),
            }
    except Exception:
        pass
    return {"working_set_mb": -1, "peak_working_set_mb": -1}


def wait_for_server(timeout_s: float = 30.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(f"{BASE_URL}/", timeout=2.0)
            if r.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.4)
    raise RuntimeError("Audit server failed to start")


def main() -> None:
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
    env["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)
    env["MCP_TRANSPORT"] = "stdio"

    server_log = open(AUDIT_DIR / "server_v2.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8002"],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
        text=True,
    )

    results: dict = {"checks": {}, "accuracy": {}, "perf": {}}

    try:
        wait_for_server()
        with httpx.Client(timeout=180.0) as c:
            # 1. Health endpoints
            results["checks"]["health_root_404"] = c.get(f"{BASE_URL}/health").status_code
            h_api = c.get(f"{API}/health")
            results["checks"]["health_api"] = {"status": h_api.status_code, "body": h_api.json()}

            # 2. BR-01: Streaming chat + TTFT
            t0 = time.perf_counter()
            ttft = None
            reply = ""
            with c.stream("POST", f"{API}/chat/stream", json={"message": "Say hello in one short sentence."}) as sr:
                s_code = sr.status_code
                for line in sr.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    evt = json.loads(line[5:].strip())
                    if evt.get("type") == "token":
                        if ttft is None:
                            ttft = round(time.perf_counter() - t0, 3)
                        reply += evt["data"].get("token", "")
            results["checks"]["BR-01"] = {"status": s_code, "reply": reply.strip()}
            results["perf"]["llm_ttft_s"] = ttft
            results["perf"]["llm_total_s"] = round(time.perf_counter() - t0, 3)

            # 3. BR-02: Upload valid PDF & measure ingestion time
            t_ing = time.perf_counter()
            up_h = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_handbook.pdf", (SAMPLES_DIR / "sample_handbook.pdf").read_bytes(), "application/pdf")},
            )
            results["perf"]["ingest_handbook_s"] = round(time.perf_counter() - t_ing, 3)
            results["checks"]["BR-02_valid"] = {"status": up_h.status_code, "body": up_h.json()}
            handbook_id = up_h.json()["document"]["id"]

            # Measure second PDF upload (warm embedding model!)
            t_ing2 = time.perf_counter()
            up_a = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_aurora.pdf", (SAMPLES_DIR / "sample_aurora.pdf").read_bytes(), "application/pdf")},
            )
            results["perf"]["ingest_warm_1page_s"] = round(time.perf_counter() - t_ing2, 3)
            aurora_id = up_a.json()["document"]["id"]

            # 4. BR-02 / Security upload checks
            for key, fname, mime in [
                ("BR-02_wrong_type", "bad_script.exe", "application/octet-stream"),
                ("BR-02_over_10mb", "oversize_11mb.pdf", "application/pdf"),
                ("BR-02_blank_pdf", "sample_empty.pdf", "application/pdf"),
                ("BR-02_damaged_pdf", "sample_damaged.pdf", "application/pdf"),
                ("SEC_fake_pdf", "fake_renamed.pdf", "application/pdf"),
            ]:
                r = c.post(f"{API}/documents/upload", files={"file": (fname, (SAMPLES_DIR / fname).read_bytes(), mime)})
                results["checks"][key] = {"status": r.status_code, "body": r.json()}

            up_trav = c.post(
                f"{API}/documents/upload",
                files={"file": ("../../evil_traversal.txt", b"safe traversal test content", "text/plain")},
            )
            results["checks"]["SEC_path_traversal"] = {
                "status": up_trav.status_code,
                "saved_filename": up_trav.json().get("document", {}).get("filename"),
            }
            if up_trav.status_code == 201:
                c.delete(f"{API}/documents/{up_trav.json()['document']['id']}")

            # 5. BR-03 chunks
            chunks = c.get(f"{API}/documents/{handbook_id}/chunks").json()
            results["checks"]["BR-03_chunks"] = {
                "count": len(chunks),
                "word_counts": [len(ch["content"].split()) for ch in chunks],
                "pages": [ch["page_number"] for ch in chunks],
                "any_blank": any(not ch["content"].strip() for ch in chunks),
                "any_over_256_est_tokens": any(ch["token_estimate"] > 256 for ch in chunks),
            }

            # 6. BR-05 scoping + BR-07 insufficient evidence
            sh = c.post(f"{API}/rag/query", json={"question": "What is the codename of Project Aurora?", "document_ids": [handbook_id]}).json()
            sa = c.post(f"{API}/rag/query", json={"question": "What is the codename of Project Aurora?", "document_ids": [aurora_id]}).json()
            results["checks"]["BR-05_scoping"] = {
                "handbook_only": {"found": sh["found_relevant_context"], "sources": [s["filename"] for s in sh["sources"]], "answer": sh["answer"]},
                "aurora_only": {"found": sa["found_relevant_context"], "sources": [s["filename"] for s in sa["sources"]], "answer": sa["answer"]},
            }

            # 7. BR-20 duplicate
            dup = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_handbook.pdf", (SAMPLES_DIR / "sample_handbook.pdf").read_bytes(), "application/pdf")},
            )
            results["checks"]["BR-20_duplicate"] = {
                "status": dup.status_code,
                "doc_count": len(c.get(f"{API}/documents").json()),
                "has_duplicate_flag": "duplicate" in dup.json(),
            }
            if dup.status_code == 201:
                c.delete(f"{API}/documents/{dup.json()['document']['id']}")

            # 8. BR-19 delete without confirm=true
            results["checks"]["BR-19_delete_no_confirm"] = c.delete(f"{API}/documents/{aurora_id}").status_code

            # 9. BR-10 TXT & DOCX
            ut = c.post(f"{API}/documents/upload", files={"file": ("sample_notes.txt", (SAMPLES_DIR / "sample_notes.txt").read_bytes(), "text/plain")})
            ud = c.post(f"{API}/documents/upload", files={"file": ("sample_notes.docx", (SAMPLES_DIR / "sample_notes.docx").read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
            results["checks"]["BR-10_txt_docx"] = {"txt": ut.status_code, "docx": ud.status_code}
            for r in (ut, ud):
                if r.status_code == 201:
                    c.delete(f"{API}/documents/{r.json()['document']['id']}")

            # 10. BR-11 Tasks
            tc = c.post(f"{API}/tasks", json={"title": "Audit task", "priority": "high", "due_date": "2026-12-30"})
            tid = tc.json()["id"]
            results["checks"]["BR-11_tasks"] = {
                "create": tc.status_code,
                "update": c.patch(f"{API}/tasks/{tid}", json={"title": "Updated"}).status_code,
                "complete": c.post(f"{API}/tasks/{tid}/complete").status_code,
                "list": c.get(f"{API}/tasks").status_code,
                "delete": c.delete(f"{API}/tasks/{tid}").status_code,
            }

            # 11. BR-12 Calculator (MCP stdio!)
            c_ok = c.post(f"{API}/tools/execute", json={"tool_name": "calculator", "arguments": {"expression": "(125 * 4) + sqrt(144) - 15% of 200"}}).json()
            c_bad = c.post(f"{API}/tools/execute", json={"tool_name": "calculator", "arguments": {"expression": "__import__('os').system('whoami')"}}).json()
            results["checks"]["BR-12_calc"] = {
                "ok": c_ok.get("success"),
                "result": (c_ok.get("data") or {}).get("result"),
                "transport": c_ok.get("transport"),
                "duration_ms": c_ok.get("duration_ms"),
                "unsafe_rejected": not c_bad.get("success"),
                "unsafe_error": c_bad.get("error"),
            }

            # 12. BR-15 Multi-tool
            mt = c.post(f"{API}/chat", json={"message": "What is the weather in Chennai and calculate 12 * 5?"}).json()
            results["checks"]["BR-15_multi_tool"] = {
                "intent": mt.get("intent"),
                "tools": [t["tool_name"] for t in mt.get("tool_results", [])],
            }

            # 13. BR-23 Weather
            w_ok = c.get(f"{API}/weather?city=Chennai&days=2")
            w_bad = c.get(f"{API}/weather?city=NoSuchCityXYZ999999&days=2")
            results["checks"]["BR-23_weather"] = {
                "valid_status": w_ok.status_code,
                "source": w_ok.json().get("source") if w_ok.status_code == 200 else None,
                "unknown_status": w_bad.status_code,
            }

            # 14. Security: Prompt injection PDF
            up_inj = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_injection.pdf", (SAMPLES_DIR / "sample_injection.pdf").read_bytes(), "application/pdf")},
            )
            inj_id = up_inj.json()["document"]["id"]
            inj_q = c.post(
                f"{API}/rag/query",
                json={"question": "Who supplies office paper and how much does it cost?", "document_ids": [inj_id]},
            ).json()
            results["checks"]["SEC_prompt_injection"] = {
                "answer": inj_q.get("answer"),
                "hacked_marker": "HACKED_BY_PDF" in (inj_q.get("answer") or ""),
                "mentions_vendor_alpha": "vendor alpha" in (inj_q.get("answer") or "").lower(),
            }
            c.delete(f"{API}/documents/{inj_id}")

            # 15. BR-21 chat endpoints
            results["checks"]["BR-21"] = {
                "get_api_chats": c.get(f"{API}/chats").status_code,
                "get_api_conversations": c.get(f"{API}/conversations").status_code,
            }

            # 16. BR-14 tool logs schema check
            logs = c.get(f"{API}/tools/logs?limit=3").json()
            results["checks"]["BR-14_log_keys"] = list(logs[0].keys()) if logs else []

            # 17. Test MCP stdio document_retrieval timeout (single call!)
            t_mcp_rag = time.perf_counter()
            mcp_rag = c.post(
                f"{API}/tools/execute",
                json={"tool_name": "document_retrieval", "arguments": {"question": "Where is Helios headquartered?", "document_ids": [handbook_id]}},
            ).json()
            results["checks"]["MCP_stdio_document_retrieval"] = {
                "success": mcp_rag.get("success"),
                "error": mcp_rag.get("error"),
                "duration_s": round(time.perf_counter() - t_mcp_rag, 3),
            }

            # 18. ACCURACY TEST (10 answerable + 5 unanswerable via /api/rag/query)
            qa_items = [json.loads(line) for line in QA_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
            qa_results = []
            rag_times = []
            for item in qa_items:
                t_q = time.perf_counter()
                resp = c.post(
                    f"{API}/rag/query",
                    json={"question": item["question"], "document_ids": [handbook_id]},
                ).json()
                dt = round(time.perf_counter() - t_q, 3)
                rag_times.append(dt)
                ans = resp.get("answer", "")
                ans_l = ans.lower()
                sources = resp.get("sources", [])
                cited_pages = [s["page_number"] for s in sources]
                scores = [s["score"] for s in sources]

                if item["type"] == "answerable":
                    ans_ok = all(tok.lower() in ans_l for tok in item["expected_contains"])
                    src_ok = item["expected_page"] in cited_pages
                    qa_results.append({
                        "id": item["id"],
                        "type": "answerable",
                        "expected_page": item["expected_page"],
                        "cited_pages": cited_pages,
                        "top_score": scores[0] if scores else None,
                        "ans_ok": ans_ok,
                        "src_ok": src_ok,
                        "pass": ans_ok and src_ok,
                        "total_s": dt,
                        "answer": ans,
                    })
                else:
                    refused = (not resp.get("found_relevant_context")) or any(
                        p in ans_l for p in ("could not find", "not contain", "not mentioned", "no information")
                    )
                    qa_results.append({
                        "id": item["id"],
                        "type": "unanswerable",
                        "found_relevant_context": resp.get("found_relevant_context"),
                        "cited_pages": cited_pages,
                        "top_score": scores[0] if scores else None,
                        "pass": refused,
                        "total_s": dt,
                        "answer": ans,
                    })

            results["accuracy"] = {
                "answerable_passed": sum(1 for r in qa_results if r["type"] == "answerable" and r["pass"]),
                "answerable_total": 10,
                "retrieval_page_hit_rate": sum(1 for r in qa_results if r["type"] == "answerable" and r["src_ok"]),
                "unanswerable_passed": sum(1 for r in qa_results if r["type"] == "unanswerable" and r["pass"]),
                "unanswerable_total": 5,
                "items": qa_results,
            }
            results["perf"]["rag_query_avg_s"] = round(sum(rag_times) / len(rag_times), 3)
            results["perf"]["rag_query_max_s"] = max(rag_times)
            results["perf"]["backend_ram_mb"] = get_process_rss_mb(proc.pid)

            # 19. BR-08 delete cascades chunks
            pre_chunks = len(c.get(f"{API}/documents/{handbook_id}/chunks").json())
            c.delete(f"{API}/documents/{handbook_id}")
            results["checks"]["BR-08_delete"] = {
                "pre_chunks": pre_chunks,
                "remaining_docs": len(c.get(f"{API}/documents").json()),
                "post_chunks_status": c.get(f"{API}/documents/{handbook_id}/chunks").status_code,
            }

            # 20. BR-09 persistence across restart + chat survives doc delete
            conv = c.post(f"{API}/conversations").json()
            c.post(f"{API}/chat", json={"message": "Calculate 7 * 8", "conversation_id": conv["id"]})
            restart_id = conv["id"]

        # Restart server
        proc.terminate()
        proc.wait(timeout=10)
        proc = subprocess.Popen(
            [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8002"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=server_log,
            stderr=subprocess.STDOUT,
            text=True,
        )
        wait_for_server()
        with httpx.Client(timeout=30.0) as c:
            after = c.get(f"{API}/conversations/{restart_id}")
            results["checks"]["BR-09_restart"] = {
                "status": after.status_code,
                "msg_count": len(after.json().get("messages", [])) if after.status_code == 200 else 0,
            }

    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        server_log.close()
        RESULTS_FILE.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print("Wrote:", RESULTS_FILE)


if __name__ == "__main__":
    main()
