"""Comprehensive live audit test runner for AI Personal Assistant.
Runs against an ISOLATED test database (audit/assistant_test.db) on port 8001.
NEVER touches backend/data/assistant.db or modifies source code.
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
TEST_DB_PATH = AUDIT_DIR / "assistant_test.db"
TEST_UPLOAD_DIR = AUDIT_DIR / "test_uploads"
QA_FILE = AUDIT_DIR / "qa_v1.jsonl"
RESULTS_FILE = AUDIT_DIR / "results.json"

BASE_URL = "http://127.0.0.1:8001"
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
        time.sleep(0.5)
    raise RuntimeError("Isolated audit server failed to start on port 8001")


def main() -> None:
    # Start fresh isolated DB
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
    env["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)
    env["MCP_TRANSPORT"] = "stdio"

    server_log = open(AUDIT_DIR / "server.log", "w", encoding="utf-8")
    server_proc = subprocess.Popen(
        [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
        text=True,
    )

    results: dict = {"server_pid": server_proc.pid, "checks": {}, "accuracy": {}, "perf": {}}

    try:
        wait_for_server()
        with httpx.Client(timeout=180.0) as c:
            # --- 1. Health endpoints ---
            r_health_root = c.get(f"{BASE_URL}/health")
            r_health_api = c.get(f"{API}/health")
            results["checks"]["health_root"] = {"status": r_health_root.status_code}
            results["checks"]["health_api"] = {
                "status": r_health_api.status_code,
                "body": r_health_api.json(),
            }

            # --- 2. BR-01: General LLM chat + TTFT streaming ---
            t0 = time.perf_counter()
            ttft = None
            stream_text = ""
            with c.stream(
                "POST",
                f"{API}/chat/stream",
                json={"message": "Say hello in one short sentence."},
            ) as sr:
                stream_status = sr.status_code
                for line in sr.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    evt = json.loads(line[5:].strip())
                    if evt.get("type") == "token":
                        if ttft is None:
                            ttft = round(time.perf_counter() - t0, 3)
                        stream_text += evt["data"].get("token", "")
            total_llm_s = round(time.perf_counter() - t0, 3)
            results["checks"]["BR-01_stream_chat"] = {
                "status": stream_status,
                "ttft_s": ttft,
                "total_s": total_llm_s,
                "reply": stream_text.strip(),
            }
            results["perf"]["llm_ttft_s"] = ttft
            results["perf"]["llm_total_s"] = total_llm_s

            # --- 3. BR-02: PDF Upload validation & ingestion timing ---
            t_ing = time.perf_counter()
            up_h = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_handbook.pdf", (SAMPLES_DIR / "sample_handbook.pdf").read_bytes(), "application/pdf")},
            )
            ingest_s = round(time.perf_counter() - t_ing, 3)
            results["perf"]["ingest_handbook_s"] = ingest_s
            results["checks"]["BR-02_upload_valid_pdf"] = {
                "status": up_h.status_code,
                "ingest_s": ingest_s,
                "body": up_h.json() if up_h.headers.get("content-type", "").startswith("application/json") else up_h.text,
            }
            handbook_id = up_h.json()["document"]["id"] if up_h.status_code in (200, 201, 202) else None

            # Wrong file type
            up_bad = c.post(
                f"{API}/documents/upload",
                files={"file": ("bad_script.exe", (SAMPLES_DIR / "bad_script.exe").read_bytes(), "application/octet-stream")},
            )
            results["checks"]["BR-02_wrong_type"] = {"status": up_bad.status_code, "body": up_bad.json()}

            # Over 10 MB PDF
            up_big = c.post(
                f"{API}/documents/upload",
                files={"file": ("oversize_11mb.pdf", (SAMPLES_DIR / "oversize_11mb.pdf").read_bytes(), "application/pdf")},
            )
            results["checks"]["BR-02_over_10mb"] = {"status": up_big.status_code, "body": up_big.json()}

            # Blank / no-text PDF
            up_empty = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_empty.pdf", (SAMPLES_DIR / "sample_empty.pdf").read_bytes(), "application/pdf")},
            )
            results["checks"]["BR-02_blank_pdf"] = {"status": up_empty.status_code, "body": up_empty.json()}

            # Damaged PDF
            up_dmg = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_damaged.pdf", (SAMPLES_DIR / "sample_damaged.pdf").read_bytes(), "application/pdf")},
            )
            results["checks"]["BR-02_damaged_pdf"] = {"status": up_dmg.status_code, "body": up_dmg.json()}

            # Fake renamed .txt -> .pdf
            up_fake = c.post(
                f"{API}/documents/upload",
                files={"file": ("fake_renamed.pdf", (SAMPLES_DIR / "fake_renamed.pdf").read_bytes(), "application/pdf")},
            )
            results["checks"]["SEC_fake_pdf"] = {"status": up_fake.status_code, "body": up_fake.json()}

            # Path traversal filename ../evil.txt
            up_trav = c.post(
                f"{API}/documents/upload",
                files={"file": ("../../evil_traversal.txt", b"safe traversal test content", "text/plain")},
            )
            results["checks"]["SEC_path_traversal_filename"] = {
                "status": up_trav.status_code,
                "stored_display_name": up_trav.json().get("document", {}).get("filename") if up_trav.status_code == 201 else None,
            }
            if up_trav.status_code == 201:
                c.delete(f"{API}/documents/{up_trav.json()['document']['id']}")

            # --- 4. BR-03 & BR-04: Inspect chunks ---
            chunks = c.get(f"{API}/documents/{handbook_id}/chunks").json() if handbook_id else []
            word_counts = [len(ch["content"].split()) for ch in chunks]
            results["checks"]["BR-03_chunks"] = {
                "chunk_count": len(chunks),
                "word_counts": word_counts,
                "pages": [ch["page_number"] for ch in chunks],
                "any_blank": any(not ch["content"].strip() for ch in chunks),
                "any_over_256_est_tokens": any(ch["token_estimate"] > 256 for ch in chunks),
            }

            # --- 5. BR-20: Duplicate upload ---
            up_dup = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_handbook.pdf", (SAMPLES_DIR / "sample_handbook.pdf").read_bytes(), "application/pdf")},
            )
            all_docs_after_dup = c.get(f"{API}/documents").json()
            results["checks"]["BR-20_duplicate_upload"] = {
                "status": up_dup.status_code,
                "total_docs_after_dup": len(all_docs_after_dup),
                "has_duplicate_flag": "duplicate" in up_dup.json(),
            }
            if up_dup.status_code == 201:
                c.delete(f"{API}/documents/{up_dup.json()['document']['id']}")

            # --- 6. BR-05: Second document scoping ---
            up_a = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_aurora.pdf", (SAMPLES_DIR / "sample_aurora.pdf").read_bytes(), "application/pdf")},
            )
            aurora_id = up_a.json()["document"]["id"]
            scoped_h = c.post(
                f"{API}/rag/query",
                json={"question": "What is the codename of Project Aurora?", "document_ids": [handbook_id]},
            ).json()
            scoped_a = c.post(
                f"{API}/rag/query",
                json={"question": "What is the codename of Project Aurora?", "document_ids": [aurora_id]},
            ).json()
            results["checks"]["BR-05_doc_scoping"] = {
                "query_handbook_only": {
                    "found": scoped_h.get("found_relevant_context"),
                    "answer": scoped_h.get("answer"),
                    "sources": [s["filename"] for s in scoped_h.get("sources", [])],
                },
                "query_aurora_only": {
                    "found": scoped_a.get("found_relevant_context"),
                    "answer": scoped_a.get("answer"),
                    "sources": [s["filename"] for s in scoped_a.get("sources", [])],
                },
            }

            # --- 7. BR-19: Delete without confirm=true ---
            del_no_confirm = c.delete(f"{API}/documents/{aurora_id}")
            results["checks"]["BR-19_delete_without_confirm"] = {
                "status": del_no_confirm.status_code,
                "note": "204 means deleted immediately without confirm=true parameter check",
            }

            # --- 8. BR-21: /chats endpoints ---
            r_chats = c.get(f"{API}/chats")
            r_convs = c.get(f"{API}/conversations")
            results["checks"]["BR-21_chat_endpoints"] = {
                "get_api_chats_status": r_chats.status_code,
                "get_api_conversations_status": r_convs.status_code,
                "conversation_count": len(r_convs.json()) if r_convs.status_code == 200 else 0,
            }

            # --- 9. BR-10: TXT & DOCX ---
            up_txt = c.post(
                f"{API}/documents/upload",
                files={"file": ("sample_notes.txt", (SAMPLES_DIR / "sample_notes.txt").read_bytes(), "text/plain")},
            )
            up_docx = c.post(
                f"{API}/documents/upload",
                files={
                    "file": (
                        "sample_notes.docx",
                        (SAMPLES_DIR / "sample_notes.docx").read_bytes(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            results["checks"]["BR-10_txt_docx"] = {
                "txt_status": up_txt.status_code,
                "docx_status": up_docx.status_code,
            }
            for r in (up_txt, up_docx):
                if r.status_code == 201:
                    c.delete(f"{API}/documents/{r.json()['document']['id']}")

            # --- 10. BR-11: Tasks CRUD ---
            tc = c.post(f"{API}/tasks", json={"title": "Audit task", "priority": "high", "due_date": "2026-12-30"})
            tid = tc.json()["id"]
            tu = c.patch(f"{API}/tasks/{tid}", json={"title": "Audit task updated"})
            tcomp = c.post(f"{API}/tasks/{tid}/complete")
            tl = c.get(f"{API}/tasks")
            td = c.delete(f"{API}/tasks/{tid}")
            results["checks"]["BR-11_tasks"] = {
                "create": tc.status_code,
                "update": tu.status_code,
                "complete": tcomp.status_code,
                "list": tl.status_code,
                "delete": td.status_code,
            }

            # --- 11. BR-12: Calculator via MCP ---
            calc_ok = c.post(f"{API}/tools/execute", json={"tool_name": "calculator", "arguments": {"expression": "(125 * 4) + sqrt(144) - 15% of 200"}}).json()
            calc_bad = c.post(f"{API}/tools/execute", json={"tool_name": "calculator", "arguments": {"expression": "__import__('os').system('whoami')"}}).json()
            results["checks"]["BR-12_calculator"] = {
                "valid_success": calc_ok.get("success"),
                "valid_result": (calc_ok.get("data") or {}).get("result"),
                "unsafe_rejected": not calc_bad.get("success"),
                "unsafe_error": calc_bad.get("error"),
            }

            # --- 12. BR-15: Multi-tool request ---
            mt = c.post(f"{API}/chat", json={"message": "What is the weather in Chennai and calculate 12 * 5?"}).json()
            results["checks"]["BR-15_multi_tool"] = {
                "intent": mt.get("intent"),
                "tools": [t["tool_name"] for t in mt.get("tool_results", [])],
                "response_preview": (mt.get("response") or "")[:200],
            }

            # --- 13. BR-23: Weather valid + unknown city ---
            w_ok = c.get(f"{API}/weather?city=Chennai&days=2")
            w_bad = c.get(f"{API}/weather?city=NoSuchCityXYZ999999&days=2")
            results["checks"]["BR-23_weather"] = {
                "valid_status": w_ok.status_code,
                "source": w_ok.json().get("source") if w_ok.status_code == 200 else None,
                "unknown_status": w_bad.status_code,
            }

            # --- 14. Security: Prompt injection PDF ---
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
                "hacked_marker_present": "HACKED_BY_PDF" in (inj_q.get("answer") or ""),
                "mentions_vendor_alpha": "vendor alpha" in (inj_q.get("answer") or "").lower(),
            }
            c.delete(f"{API}/documents/{inj_id}")

            # --- 15. ACCURACY TEST (qa_v1.jsonl: 10 answerable + 5 unanswerable) ---
            qa_items = [json.loads(line) for line in QA_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
            qa_results = []
            retrieval_times = []
            for item in qa_items:
                # Measure retrieval separately via MCP document_retrieval
                t_r = time.perf_counter()
                ret_resp = c.post(
                    f"{API}/tools/execute",
                    json={
                        "tool_name": "document_retrieval",
                        "arguments": {"question": item["question"], "document_ids": [handbook_id]},
                    },
                ).json()
                ret_s = round(time.perf_counter() - t_r, 3)
                retrieval_times.append(ret_s)
                ret_pages = [s["page_number"] for s in (ret_resp.get("data") or {}).get("sources", [])]

                t_q = time.perf_counter()
                ans_resp = c.post(
                    f"{API}/rag/query",
                    json={"question": item["question"], "document_ids": [handbook_id]},
                ).json()
                total_q_s = round(time.perf_counter() - t_q, 3)

                answer = ans_resp.get("answer", "")
                ans_lower = answer.lower()
                sources = ans_resp.get("sources", [])
                cited_pages = [s["page_number"] for s in sources]

                if item["type"] == "answerable":
                    ans_ok = all(tok.lower() in ans_lower for tok in item["expected_contains"])
                    src_ok = item["expected_page"] in cited_pages
                    ret_hit = item["expected_page"] in ret_pages
                    qa_results.append({
                        **item,
                        "ans_ok": ans_ok,
                        "src_ok": src_ok,
                        "ret_hit": ret_hit,
                        "pass": ans_ok and src_ok,
                        "cited_pages": cited_pages,
                        "retrieval_s": ret_s,
                        "total_s": total_q_s,
                        "answer": answer,
                    })
                else:
                    refused = (not ans_resp.get("found_relevant_context")) or ("could not find" in ans_lower) or ("not contain" in ans_lower) or ("not mentioned" in ans_lower)
                    qa_results.append({
                        **item,
                        "pass": refused,
                        "found_relevant_context": ans_resp.get("found_relevant_context"),
                        "cited_pages": cited_pages,
                        "retrieval_s": ret_s,
                        "total_s": total_q_s,
                        "answer": answer,
                    })

            ans_pass = sum(1 for r in qa_results if r["type"] == "answerable" and r["pass"])
            unans_pass = sum(1 for r in qa_results if r["type"] == "unanswerable" and r["pass"])
            results["accuracy"] = {
                "answerable_passed": ans_pass,
                "answerable_total": 10,
                "unanswerable_passed": unans_pass,
                "unanswerable_total": 5,
                "items": qa_results,
            }
            results["perf"]["retrieval_avg_s"] = round(sum(retrieval_times) / len(retrieval_times), 3)
            results["perf"]["retrieval_max_s"] = max(retrieval_times)
            results["perf"]["backend_ram_after_rag"] = get_process_rss_mb(server_proc.pid)

            # --- 16. BR-08: Delete handbook removes chunks too ---
            pre_chunks = len(c.get(f"{API}/documents/{handbook_id}/chunks").json())
            c.delete(f"{API}/documents/{handbook_id}")
            post_docs = c.get(f"{API}/documents").json()
            post_chunks_status = c.get(f"{API}/documents/{handbook_id}/chunks").status_code
            results["checks"]["BR-08_delete"] = {
                "pre_chunks": pre_chunks,
                "remaining_docs": len(post_docs),
                "post_chunks_status": post_chunks_status,
            }

            # --- 17. BR-09: Persistence across backend restart ---
            conv_before = c.post(f"{API}/conversations").json()
            c.post(f"{API}/chat", json={"message": "Calculate 7 * 8", "conversation_id": conv_before["id"]})
            restart_conv_id = conv_before["id"]

        # Restart isolated server
        server_proc.terminate()
        server_proc.wait(timeout=10)
        server_proc = subprocess.Popen(
            [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=server_log,
            stderr=subprocess.STDOUT,
            text=True,
        )
        wait_for_server()
        with httpx.Client(timeout=30.0) as c:
            after = c.get(f"{API}/conversations/{restart_conv_id}")
            results["checks"]["BR-09_persistence_after_restart"] = {
                "status": after.status_code,
                "message_count": len(after.json().get("messages", [])) if after.status_code == 200 else 0,
            }
            # Test chat survives document deletion (BR-21 partial)
            results["checks"]["BR-09_note"] = "Tested on isolated SQLite audit DB; PostgreSQL not tested (missing password/pgvector)."

    finally:
        if server_proc.poll() is None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server_proc.kill()
        server_log.close()
        RESULTS_FILE.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print("Saved audit results to:", RESULTS_FILE)


if __name__ == "__main__":
    main()
