/**
 * Resumable Binary Chunked Upload Client for Nexora AI.
 *
 * Distinct from RAG text chunking:
 * 1. Fetches authoritative upload limits from GET /api/documents/uploads/config
 * 2. Splits files into binary parts (default 5 MB from backend)
 * 3. Computes SHA-256 checksums via Web Crypto (when available)
 * 4. Uploads parts with bounded concurrency + automatic retry with backoff
 * 5. Persists session ID in localStorage so interrupted uploads RESUME missing parts
 * 6. Finalizes upload -> backend verifies, assembles ONE logical file & launches RAG ingestion
 */

import { authHeaders } from './saasApi';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api';
const RESUME_KEY_PREFIX = 'nexora_upload_resume_';

let _cachedConfig = null;

async function parseJson(res) {
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) {
    const msg =
      (data && data.error && data.error.message) ||
      (data && data.detail) ||
      (typeof data === 'string' && data) ||
      `Upload failed (HTTP ${res.status})`;
    const err = new Error(msg);
    err.status = res.status;
    err.code = data?.error?.code;
    throw err;
  }
  return data;
}

export async function getUploadConfig(force = false) {
  if (_cachedConfig && !force) return _cachedConfig;
  const res = await fetch(`${API_BASE}/documents/uploads/config`, {
    headers: authHeaders(),
  });
  _cachedConfig = await parseJson(res);
  return _cachedConfig;
}

async function sha256Hex(buffer) {
  if (!globalThis.crypto?.subtle) return null;
  try {
    const digest = await globalThis.crypto.subtle.digest('SHA-256', buffer);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  } catch {
    return null;
  }
}

function resumeStorageKey(file) {
  return `${RESUME_KEY_PREFIX}${file.name}:${file.size}:${file.lastModified}`;
}

function readResumeSessionId(file) {
  try {
    return localStorage.getItem(resumeStorageKey(file)) || null;
  } catch {
    return null;
  }
}

function saveResumeSessionId(file, sessionId) {
  try {
    localStorage.setItem(resumeStorageKey(file), sessionId);
  } catch {
    // ignore storage errors
  }
}

function clearResumeSessionId(file) {
  try {
    localStorage.removeItem(resumeStorageKey(file));
  } catch {
    // ignore
  }
}

/**
 * Upload a File using resumable binary chunking.
 * Reports REAL upload progress (0-45% binary transfer, 45-50% verification/assembly).
 * After finalize, returns the backend `DocumentProcessingJob` so existing SSE takes over (50-100%).
 */
export async function uploadFileResumable(
  file,
  {
    mode = 'auto',
    targetDocumentId = null,
    useOcr = false,
    onProgress,
    onCancelRef,
    signal,
  } = {}
) {
  const cfg = await getUploadConfig();
  const maxBytes = cfg.max_file_size_bytes;
  if (file.size > maxBytes) {
    throw new Error(`File exceeds maximum allowed size of ${cfg.max_file_size_mb} MB.`);
  }

  onProgress?.({ stage: 'preparing', percent: 2, bytesUploaded: 0, message: 'Preparing file for upload...' });

  let cancelled = false;
  let activeSessionId = null;
  const internalControllers = new Set();

  if (onCancelRef) {
    onCancelRef.current = async () => {
      cancelled = true;
      internalControllers.forEach((c) => c.abort());
      if (activeSessionId) {
        await fetch(`${API_BASE}/documents/uploads/${activeSessionId}`, {
          method: 'DELETE',
          headers: authHeaders(),
        }).catch(() => {});
        clearResumeSessionId(file);
      }
    };
  }

  // Try resuming an existing incomplete upload session for this exact file
  let session = null;
  const prevSessionId = readResumeSessionId(file);
  if (prevSessionId) {
    try {
      const res = await fetch(`${API_BASE}/documents/uploads/${prevSessionId}`, {
        headers: authHeaders(),
      });
      if (res.ok) {
        const existing = await res.json();
        if (['initialized', 'uploading', 'failed'].includes(existing.status)) {
          session = existing;
        }
      }
    } catch {
      session = null;
    }
  }

  if (!session) {
    // Only compute full-file SHA-256 directly in browser for files <= 100 MB to avoid browser tab freeze
    let fullSha = null;
    if (file.size <= 100 * 1024 * 1024 && globalThis.crypto?.subtle) {
      const buf = await file.arrayBuffer();
      fullSha = await sha256Hex(buf);
    }
    const initRes = await fetch(`${API_BASE}/documents/uploads/init`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({
        filename: file.name,
        file_size_bytes: file.size,
        mime_type: file.type || 'application/octet-stream',
        file_sha256: fullSha,
        upload_mode: mode,
        target_document_id: targetDocumentId,
        use_ocr: Boolean(useOcr),
      }),
      signal,
    });
    session = await parseJson(initRes);
    saveResumeSessionId(file, session.session_id);
  }

  activeSessionId = session.session_id;
  const chunkSize = session.chunk_size_bytes;
  const totalChunks = session.total_chunks;
  const uploadedSet = new Set(session.uploaded_chunks || []);
  let bytesUploaded = session.bytes_uploaded || 0;

  const missing = [];
  for (let i = 0; i < totalChunks; i++) {
    if (!uploadedSet.has(i)) missing.push(i);
  }

  const concurrency = Math.max(1, Math.min(cfg.max_concurrent_uploads || 3, missing.length || 1));

  async function uploadSinglePart(index) {
    const start = index * chunkSize;
    const end = Math.min(file.size, start + chunkSize);
    const blob = file.slice(start, end);
    const buffer = await blob.arrayBuffer();
    const partHash = await sha256Hex(buffer);

    let lastErr = null;
    for (let attempt = 1; attempt <= 3; attempt++) {
      if (cancelled) {
        const abortErr = new Error('Upload cancelled.');
        abortErr.aborted = true;
        throw abortErr;
      }
      const ctrl = new AbortController();
      internalControllers.add(ctrl);
      try {
        const headers = authHeaders({ 'Content-Type': 'application/octet-stream' });
        if (partHash) headers['X-Chunk-Sha256'] = partHash;
        const partRes = await fetch(`${API_BASE}/documents/uploads/${activeSessionId}/parts/${index}`, {
          method: 'PUT',
          headers,
          body: buffer,
          signal: ctrl.signal,
        });
        await parseJson(partRes);
        internalControllers.delete(ctrl);
        bytesUploaded += buffer.byteLength;
        uploadedSet.add(index);
        const pct = Math.min(45, Math.max(4, Math.round((bytesUploaded / Math.max(1, file.size)) * 45)));
        onProgress?.({
          stage: 'uploading',
          percent: pct,
          bytesUploaded,
          partsDone: uploadedSet.size,
          totalParts: totalChunks,
          message: `Uploading parts (${uploadedSet.size}/${totalChunks})...`,
        });
        return;
      } catch (err) {
        internalControllers.delete(ctrl);
        if (err.name === 'AbortError' || cancelled) {
          const abortErr = new Error('Upload cancelled.');
          abortErr.aborted = true;
          throw abortErr;
        }
        lastErr = err;
        if (attempt < 3) {
          await new Promise((r) => setTimeout(r, 400 * attempt));
        }
      }
    }
    throw lastErr || new Error(`Failed uploading part ${index + 1}/${totalChunks}.`);
  }

  let cursor = 0;
  const workers = Array.from({ length: concurrency }, async () => {
    while (cursor < missing.length) {
      const idx = missing[cursor++];
      await uploadSinglePart(idx);
    }
  });
  await Promise.all(workers);

  if (cancelled) {
    const abortErr = new Error('Upload cancelled.');
    abortErr.aborted = true;
    throw abortErr;
  }

  onProgress?.({
    stage: 'assembling',
    percent: 48,
    bytesUploaded: file.size,
    partsDone: totalChunks,
    totalParts: totalChunks,
    message: 'Verifying checksum & reassembling file...',
  });

  const finRes = await fetch(`${API_BASE}/documents/uploads/${activeSessionId}/finalize`, {
    method: 'POST',
    headers: authHeaders(),
    signal,
  });
  const finData = await parseJson(finRes);
  clearResumeSessionId(file);
  return finData;
}
