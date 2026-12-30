import { useCallback, useEffect, useRef } from 'react';
import { useRecoilValue } from 'recoil';
import { toast } from 'sonner';

import {
  currentThreadIdState,
  sessionIdState,
  useChatTransport
} from '@chainlit/react-client';

import { useTranslation } from '@/components/i18n/Translator';

/** How long a click waits for the session before it is told there is none. */
export const SESSION_WAIT_MS = 8000;

/** One toast for the takeover and for every click after it (`App`). */
export const OPEN_ELSEWHERE = 'common.status.error.openElsewhere';

export interface SessionHandleOptions {
  /**
   * Wait for a missing handle. Off where there is no session by design (a
   * read-only transcript): there a call is dropped at once and silently,
   * as before -- no 8 s wait, no toast for an element's update on mount.
   */
  wait?: boolean;
  timeoutMs?: number;
}

/**
 * The session handle for a click, waited for rather than read.
 *
 * `POST /project/action` addresses a live session by the id `session.ready`
 * brought; `clear()` drops it and the successor's handshake brings the next.
 * A click in that gap -- a resumed thread still connecting, a socket being
 * rebuilt -- used to return without a word: the button looked pressed and
 * nothing happened, and the server never heard of it (stand 759d4bdf,
 * 23.12). Now the click waits for the handle and, if none comes in time,
 * says "could not reach the server" instead of swallowing the click.
 *
 * What a waiting call never does:
 * - outlive its screen: unmounted, it is dropped without a word;
 * - change threads: a call made in thread T is not sent once the window
 *   speaks for another one -- the server looks callbacks up by name, so an
 *   old thread's action would run in the new session;
 * - multiply: one wait per instance (one timer, one toast), and a call
 *   with a ``key`` already waiting joins it -- a paid action pressed three
 *   times while connecting is one request, one charge.
 *
 * A window another one took the conversation from (close 4409) still holds
 * the handle, and the session behind it is alive: a click would run -- and
 * charge -- with its answer drawn in the other window. Such a call is not
 * sent; the person is told where the chat is.
 */
export function useSessionHandle({
  wait = true,
  timeoutMs = SESSION_WAIT_MS
}: SessionHandleOptions = {}) {
  const sessionId = useRecoilValue(sessionIdState);
  const threadId = useRecoilValue(currentThreadIdState);
  const transport = useChatTransport();
  const { t } = useTranslation();

  // Read in render, not after it: a call from a child's effect in the same
  // commit must neither wait for a handle that is already here nor go to
  // the one `clear()` just dropped.
  const latest = useRef(sessionId);
  latest.current = sessionId;
  const thread = useRef(threadId);
  thread.current = threadId;
  const say = useRef(t);
  say.current = t;

  const gone = useRef(false);
  const waiting = useRef<{
    promise: Promise<string | undefined>;
    settle: (id: string | undefined) => void;
  }>();
  const pending = useRef(new Map<string, Promise<unknown>>());

  useEffect(() => {
    if (sessionId) waiting.current?.settle(sessionId);
  }, [sessionId]);

  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
      waiting.current?.settle(undefined);
    };
  }, []);

  const handle = useCallback((): Promise<string | undefined> => {
    if (waiting.current) return waiting.current.promise;
    let settle!: (id: string | undefined) => void;
    const promise = new Promise<string | undefined>((resolve) => {
      const timer = setTimeout(() => settle(undefined), timeoutMs);
      settle = (id) => {
        clearTimeout(timer);
        waiting.current = undefined;
        if (!id && !gone.current) {
          console.warn('[chainlit] no session to address; click dropped');
          toast.error(say.current('common.status.error.serverConnection'));
        }
        resolve(id);
      };
    });
    waiting.current = { promise, settle };
    return promise;
  }, [timeoutMs]);

  /**
   * Run ``call`` against the session. With the handle there it runs now, in
   * the same tick (an element reading its own update back must not see a
   * stale one); without it, once the handle comes -- or never, then
   * ``undefined``.
   */
  return useCallback(
    <T>(
      call: (sessionId: string) => T,
      key?: string
    ): T | Promise<T | undefined> | undefined => {
      // Read at the click: nothing here renders the connection's state.
      if (wait && transport.getSnapshot().superseded) {
        toast.info(say.current(OPEN_ELSEWHERE), { id: OPEN_ELSEWHERE });
        return undefined;
      }
      if (latest.current) return call(latest.current);
      if (!wait) return undefined;
      const joined = key ? pending.current.get(key) : undefined;
      if (joined) return joined as Promise<T | undefined>;
      const pinned = thread.current;
      const run = handle()
        .then((id) => {
          if (!id || gone.current) return undefined;
          if (pinned && thread.current !== pinned) {
            console.warn(
              `[chainlit] call made in thread ${pinned} not sent: the window now speaks for another`
            );
            return undefined;
          }
          return call(id);
        })
        .finally(() => {
          if (key) pending.current.delete(key);
        });
      if (key) pending.current.set(key, run);
      return run;
    },
    [handle, wait, transport]
  );
}
