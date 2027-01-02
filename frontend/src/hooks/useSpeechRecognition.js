import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';

const PREFERRED_AUDIO_TYPES = [
  { mimeType: 'audio/webm;codecs=opus', ext: 'webm' },
  { mimeType: 'audio/webm', ext: 'webm' },
  { mimeType: 'audio/mp4', ext: 'm4a' },
  { mimeType: 'audio/ogg;codecs=opus', ext: 'ogg' },
  { mimeType: 'audio/wav', ext: 'wav' },
];

const MIN_AUDIO_BYTES = 256;

function isMediaRecorderSupported() {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') return false;
  return Boolean(navigator.mediaDevices?.getUserMedia && typeof window.MediaRecorder === 'function');
}

function pickSupportedAudioFormat() {
  if (typeof window === 'undefined' || typeof window.MediaRecorder !== 'function') {
    return { mimeType: '', ext: 'webm' };
  }
  const canCheck = typeof window.MediaRecorder.isTypeSupported === 'function';
  if (!canCheck) return { mimeType: '', ext: 'webm' };
  for (const candidate of PREFERRED_AUDIO_TYPES) {
    if (window.MediaRecorder.isTypeSupported(candidate.mimeType)) {
      return candidate;
    }
  }
  return { mimeType: '', ext: 'webm' };
}

function extensionForMime(mimeType, fallback = 'webm') {
  const base = (mimeType || '').split(';', 1)[0].trim().toLowerCase();
  if (base.includes('mp4') || base.includes('m4a')) return 'm4a';
  if (base.includes('ogg') || base.includes('opus')) return 'ogg';
  if (base.includes('wav')) return 'wav';
  if (base.includes('mpeg') || base.includes('mp3')) return 'mp3';
  if (base.includes('flac')) return 'flac';
  if (base.includes('webm')) return 'webm';
  return fallback;
}

function formatLanguageLabel(rawLanguage) {
  const clean = (rawLanguage || '').trim();
  if (!clean) return null;
  return clean
    .split(/[\s_-]+/)
    .map((part) => (part ? part[0].toUpperCase() + part.slice(1).toLowerCase() : ''))
    .join(' ');
}

function mapMicError(err) {
  const name = err?.name || '';
  if (name === 'NotAllowedError' || name === 'PermissionDeniedError' || name === 'SecurityError') {
    return 'Microphone permission was denied. Please allow microphone access in your browser settings and try again.';
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
    return 'No microphone was found. Please connect a microphone and try again.';
  }
  if (name === 'NotReadableError' || name === 'TrackStartError') {
    return 'Your microphone is busy or unavailable. Close other apps using it and try again.';
  }
  return 'Could not start microphone recording. Please try again.';
}

/**
 * Joins existing typed text and newly recognized speech cleanly without double spaces.
 */
export function mergeTranscript(baseText, addition) {
  const cleanAdd = (addition || '').trim();
  if (!cleanAdd) return baseText || '';
  if (!baseText) return cleanAdd;
  const needsSpace = !/\s$/.test(baseText);
  return `${baseText}${needsSpace ? ' ' : ''}${cleanAdd}`;
}

/**
 * Multilingual voice-to-text hook with true automatic language detection.
 *
 * Uses MediaRecorder to capture audio ONLY while the user records, releases
 * microphone tracks immediately on stop/unmount, and transcribes through
 * Nexora's authenticated backend Whisper endpoint (English, Tamil, Hindi,
 * and 90+ languages — no manual language selection required).
 *
 * Never auto-sends the chat message.
 */
export function useSpeechRecognition({ onTranscriptChange } = {}) {
  const [isSupported] = useState(() => isMediaRecorderSupported());
  const [isListening, setIsListening] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [detectedLanguage, setDetectedLanguage] = useState(null);
  const [error, setError] = useState(null);

  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksRef = useRef([]);
  const formatRef = useRef({ mimeType: '', ext: 'webm' });
  const baseTextRef = useRef('');
  const cancelNextUploadRef = useRef(false);
  const abortControllerRef = useRef(null);
  const onTranscriptChangeRef = useRef(onTranscriptChange);
  onTranscriptChangeRef.current = onTranscriptChange;

  const clearError = useCallback(() => setError(null), []);
  const clearDetectedLanguage = useCallback(() => setDetectedLanguage(null), []);

  const releaseStream = useCallback(() => {
    const stream = streamRef.current;
    if (stream) {
      stream.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore
        }
      });
      streamRef.current = null;
    }
  }, []);

  const transcribeCapturedAudio = useCallback(async (chunks, chosenFormat, baseText) => {
    const rawMime = chunks[0]?.type || chosenFormat.mimeType || 'audio/webm';
    const blob = new Blob(chunks, { type: rawMime });
    if (blob.size < MIN_AUDIO_BYTES) {
      setError('Recording was too short. Please speak clearly and try again.');
      return;
    }

    const ext = extensionForMime(rawMime, chosenFormat.ext);
    const filename = `recording.${ext}`;

    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const controller = new AbortController();
    abortControllerRef.current = controller;
    setIsTranscribing(true);

    try {
      const result = await api.transcribeAudio(blob, filename, { signal: controller.signal });
      const text = (result?.text || '').trim();
      if (!text) {
        setError('No speech was detected. Please speak clearly and try again.');
        return;
      }
      setDetectedLanguage(formatLanguageLabel(result?.language));
      onTranscriptChangeRef.current?.(mergeTranscript(baseText, text));
    } catch (err) {
      if (err?.name === 'AbortError') return;
      setError(err?.message || 'Could not transcribe audio. Please try again.');
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
        setIsTranscribing(false);
      }
    }
  }, []);

  const stopListening = useCallback(() => {
    const recorder = recorderRef.current;
    setIsListening(false);
    if (recorder && recorder.state !== 'inactive') {
      try {
        recorder.stop();
      } catch {
        releaseStream();
      }
    } else {
      releaseStream();
    }
  }, [releaseStream]);

  const cancelListening = useCallback(() => {
    cancelNextUploadRef.current = true;
    stopListening();
  }, [stopListening]);

  const startListening = useCallback(
    async (initialText = '') => {
      setError(null);
      setDetectedLanguage(null);

      if (!isMediaRecorderSupported()) {
        setError('Voice input is not supported in this browser. Please use Chrome, Edge, Firefox, or Safari.');
        return false;
      }
      if (isTranscribing) return false;

      // Abort any stale recorder before starting a fresh recording
      if (recorderRef.current && recorderRef.current.state !== 'inactive') {
        cancelNextUploadRef.current = true;
        try {
          recorderRef.current.stop();
        } catch {
          // ignore
        }
      }
      releaseStream();

      baseTextRef.current = initialText || '';
      chunksRef.current = [];
      cancelNextUploadRef.current = false;

      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (err) {
        setError(mapMicError(err));
        return false;
      }

      streamRef.current = stream;
      const chosenFormat = pickSupportedAudioFormat();
      formatRef.current = chosenFormat;

      let recorder;
      try {
        recorder = chosenFormat.mimeType
          ? new window.MediaRecorder(stream, { mimeType: chosenFormat.mimeType })
          : new window.MediaRecorder(stream);
      } catch {
        releaseStream();
        setError('Could not initialize audio recording in this browser.');
        return false;
      }

      recorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event?.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onerror = () => {
        setIsListening(false);
        releaseStream();
        setError('Microphone recording was interrupted. Please try again.');
      };

      recorder.onstop = () => {
        const capturedChunks = chunksRef.current;
        const capturedBase = baseTextRef.current;
        const capturedFormat = formatRef.current;
        const shouldCancel = cancelNextUploadRef.current;

        chunksRef.current = [];
        cancelNextUploadRef.current = false;
        recorderRef.current = null;
        setIsListening(false);
        releaseStream();

        if (!shouldCancel && capturedChunks.length > 0) {
          transcribeCapturedAudio(capturedChunks, capturedFormat, capturedBase);
        } else if (!shouldCancel) {
          setError('No audio was captured. Please speak clearly and try again.');
        }
      };

      try {
        recorder.start(250);
        setIsListening(true);
        return true;
      } catch {
        recorderRef.current = null;
        releaseStream();
        setIsListening(false);
        setError('Could not start microphone recording. Please try again.');
        return false;
      }
    },
    [isTranscribing, releaseStream, transcribeCapturedAudio]
  );

  // Release microphone & abort pending transcription immediately on unmount
  useEffect(() => {
    return () => {
      cancelNextUploadRef.current = true;
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
        abortControllerRef.current = null;
      }
      const recorder = recorderRef.current;
      if (recorder && recorder.state !== 'inactive') {
        try {
          recorder.stop();
        } catch {
          // ignore
        }
      }
      releaseStream();
    };
  }, [releaseStream]);

  return {
    isSupported,
    isListening,
    isTranscribing,
    detectedLanguage,
    error,
    setError,
    clearError,
    clearDetectedLanguage,
    startListening,
    stopListening,
    cancelListening,
  };
}
