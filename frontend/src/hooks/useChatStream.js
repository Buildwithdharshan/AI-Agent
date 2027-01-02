import { useCallback, useRef, useState } from 'react';
import { api } from '../lib/api';
import { getActiveUserId, getSessionEpoch } from '../lib/saasApi';

export function useChatStream({ onConversationUpdated }) {
  const [messages, setMessages] = useState([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [activeTools, setActiveTools] = useState([]);
  const [error, setError] = useState(null);
  const abortRef = useRef(null);
  const streamTokenRef = useRef(0);

  const stopGeneration = useCallback(() => {
    streamTokenRef.current += 1;
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setIsStreaming(false);
    setStatusMessage('');
  }, []);

  const resetMessages = useCallback((initial = []) => {
    streamTokenRef.current += 1;
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setMessages(Array.isArray(initial) ? initial : []);
    setError(null);
    setActiveTools([]);
    setStatusMessage('');
    setIsStreaming(false);
  }, []);

  const sendMessage = useCallback(
    async ({
      text,
      conversationId,
      chatType = 'general',
      useRag = true,
      documentIds = null,
      selectedDocumentId = null,
      selectedVersionId = null,
      confirmAction = false,
      provider = null,
      model = null,
    }) => {
      const trimmed = text.trim();
      if (!trimmed || isStreaming) return null;

      // Capture session identity & monotonic epoch so async responses from a logged-out user
      // can NEVER be rendered into a newly logged-in user's chat interface.
      const epochAtStart = getSessionEpoch();
      const userIdAtStart = getActiveUserId();
      const myStreamToken = streamTokenRef.current + 1;
      streamTokenRef.current = myStreamToken;

      const isStale = () =>
        streamTokenRef.current !== myStreamToken ||
        getSessionEpoch() !== epochAtStart ||
        getActiveUserId() !== userIdAtStart;

      setError(null);
      setIsStreaming(true);
      setStatusMessage('Thinking...');
      setActiveTools([]);

      const userMsg = {
        id: `temp-user-${Date.now()}`,
        role: 'user',
        content: trimmed,
        created_at: new Date().toISOString(),
      };
      const assistantId = `temp-assistant-${Date.now()}`;
      const assistantMsg = {
        id: assistantId,
        role: 'assistant',
        content: '',
        intent: null,
        model: null,
        sources_json: [],
        tools_json: [],
        metadata_json: {},
        created_at: new Date().toISOString(),
        streaming: true,
      };

      setMessages((prev) => [...prev, userMsg, assistantMsg]);

      let resolvedConvId = conversationId;
      const controller = new AbortController();
      abortRef.current = controller;

      try {
        await api.streamChat({
          message: trimmed,
          conversationId,
          chatType,
          useRag,
          documentIds,
          selectedDocumentId,
          selectedVersionId,
          confirmAction,
          provider,
          model,
          signal: controller.signal,
          onEvent: (evt) => {
            if (isStale()) return;
            const { type, data } = evt;
            if (type === 'status') {
              setStatusMessage(data.message || 'Working...');
            } else if (type === 'meta') {
              resolvedConvId = data.conversation_id || resolvedConvId;
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        intent: data.intent,
                        metadata_json: {
                          ...m.metadata_json,
                          router_source: data.router_source,
                          requires_confirmation: data.requires_confirmation,
                        },
                      }
                    : m
                )
              );
            } else if (type === 'tool_start') {
              const FRIENDLY_LABELS = {
                weather_lookup: 'Checking weather...',
                calculator: 'Calculating...',
                task_management: 'Updating your tasks...',
                datetime_info: 'Checking date & time...',
                document_retrieval: 'Checking your selected document...',
                chat_history: 'Updating chat history...',
                document_management: 'Loading your documents...',
              };
              setStatusMessage(FRIENDLY_LABELS[data.tool_name] || 'Working on it...');
              setActiveTools((prev) => [
                ...prev,
                { tool_name: data.tool_name, state: 'running', arguments: data.arguments },
              ]);
            } else if (type === 'tool_result') {
              setActiveTools((prev) =>
                prev.map((t) =>
                  t.tool_name === data.tool_name && t.state === 'running'
                    ? { ...t, state: data.success ? 'done' : 'error', summary: data.summary, duration_ms: data.duration_ms }
                    : t
                )
              );
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? { ...m, tools_json: [...(m.tools_json || []), data] }
                    : m
                )
              );
            } else if (type === 'sources') {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, sources_json: data.sources || [] } : m
                )
              );
            } else if (type === 'token') {
              setStatusMessage('');
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, content: (m.content || '') + (data.token || '') } : m
                )
              );
            } else if (type === 'error') {
              setError(data.message || 'An error occurred while generating a response.');
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        content: m.content || `⚠️ ${data.message || 'Generation failed.'}`,
                        model: data.model ?? m.model,
                        metadata_json: {
                          ...m.metadata_json,
                          error_code: data.code || null,
                          error_provider: data.provider || provider || null,
                          error_model: data.model || model || null,
                        },
                        streaming: false,
                        isError: true,
                      }
                    : m
                )
              );
            } else if (type === 'done') {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        content: data.content ?? m.content,
                        intent: data.intent ?? m.intent,
                        model: data.model ?? m.model,
                        sources_json: data.sources ?? m.sources_json,
                        tools_json: data.tools ?? m.tools_json,
                        metadata_json: data.metadata ?? m.metadata_json,
                        streaming: false,
                      }
                    : m
                )
              );
            }
          },
        });
        if (isStale()) return null;
        onConversationUpdated?.(resolvedConvId);
        return resolvedConvId;
      } catch (err) {
        if (isStale()) return null;
        if (err.name === 'AbortError') {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? { ...m, streaming: false, metadata_json: { ...m.metadata_json, stopped_early: true } }
                : m
            )
          );
          return resolvedConvId;
        }
        setError(err.message || 'Failed to reach backend server.');
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, content: `⚠️ ${err.message || 'Request failed.'}`, streaming: false, isError: true }
              : m
          )
        );
        return resolvedConvId;
      } finally {
        if (streamTokenRef.current === myStreamToken) {
          abortRef.current = null;
          setIsStreaming(false);
          setStatusMessage('');
        }
      }
    },
    [isStreaming, onConversationUpdated]
  );

  return {
    messages,
    isStreaming,
    statusMessage,
    activeTools,
    error,
    setError,
    sendMessage,
    stopGeneration,
    resetMessages,
  };
}
