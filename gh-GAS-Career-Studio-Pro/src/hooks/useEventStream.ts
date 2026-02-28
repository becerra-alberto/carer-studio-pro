import { useEffect, useState } from 'react';

type EventType = 'application.captured' | 'analysis.completed' | 'run.completed' | 'connected' | 'ping';

export function useEventStream() {
  const [isConnected, setIsConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<{ type: EventType; data: any } | null>(null);

  useEffect(() => {
    const eventSource = new EventSource('/api/v1/events/stream');

    eventSource.onopen = () => {
      setIsConnected(true);
    };

    eventSource.onerror = () => {
      setIsConnected(false);
      eventSource.close();
      // Auto-reconnect logic is handled by browser for EventSource, 
      // but we can add custom backoff if needed.
      // For now, let's rely on browser's retry.
    };

    const handleEvent = (type: EventType) => (event: MessageEvent) => {
      const data = JSON.parse(event.data);
      setLastEvent({ type, data });
    };

    eventSource.addEventListener('connected', handleEvent('connected'));
    eventSource.addEventListener('application.captured', handleEvent('application.captured'));
    eventSource.addEventListener('analysis.completed', handleEvent('analysis.completed'));
    eventSource.addEventListener('run.completed', handleEvent('run.completed'));
    
    // Ping to keep connection alive
    eventSource.addEventListener('ping', () => {});

    return () => {
      eventSource.close();
    };
  }, []);

  return { isConnected, lastEvent };
}
