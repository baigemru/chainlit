import { useCallback, useEffect, useRef } from 'react';
import { useRecoilValue } from 'recoil';
import { toast } from 'sonner';

import { sessionIdState } from '@chainlit/react-client';

import { useTranslation } from '@/components/i18n/Translator';

/** How long a click waits for the session before it is told there is none. */
export const SESSION_WAIT_MS = 8000;

/**
 * The session handle for a click, waited for rather than read.
 *
 * `POST /project/action` addresses a live session by the id `session.ready`
 * brought; `clear()` drops it and the successor's handshake brings the next.
 * A click in that gap -- a resumed thread still connecting, a socket being
 * rebuilt -- used to return without a word: the button looked pressed and
 * nothing happened, and the server never heard of it. Now the click waits
 * for the handle (it usually comes within a second) and, if it does not,
 * says "could not reach the server" instead of swallowing the click.
 */
export function useSessionHandle(timeoutMs: number = SESSION_WAIT_MS) {
  const sessionId = useRecoilValue(sessionIdState);
  const { t } = useTranslation();
  // Read in render, not after it: a call from a child's effect in the same
  // commit must neither wait for a handle that is already here nor go to
  // the one `clear()` just dropped.
  const latest = useRef(sessionId);
  latest.current = sessionId;
  const say = useRef(t);
  say.current = t;
  const waiters = useRef(new Set<(id: string | undefined) => void>());
  const gone = useRef(false);
  /** Calls waiting, by key: a second press of the same thing joins the first. */
  const pending = useRef(new Map<string, Promise<unknown>>());

  useEffect(() => {
    if (!sessionId) return;
    const woken = [...waiters.current];
    waiters.current.clear();
    woken.forEach((resolve) => resolve(sessionId));
  }, [sessionId]);

  // Unmounted while waiting -- `clear()` took the feed away, the person left
  // the page: the click belonged to a screen that is gone. Drop it without a
  // word, and never let it reach whatever session comes next.
  useEffect(() => {
    gone.current = false;
    const current = waiters.current;
    return () => {
      gone.current = true;
      [...current].forEach((done) => done(undefined));
    };
  }, []);

  const wait = useCallback((): Promise<string | undefined> => {
    return new Promise((resolve) => {
      const done = (id: string | undefined) => {
        clearTimeout(timer);
        waiters.current.delete(done);
        if (!id && !gone.current) {
          console.warn('[chainlit] no session to address; click dropped');
          toast.error(say.current('common.status.error.serverConnection'));
        }
        resolve(id);
      };
      const timer = setTimeout(() => done(undefined), timeoutMs);
      waiters.current.add(done);
    });
  }, [timeoutMs]);

  /**
   * Run ``call`` against the session. With the handle there it runs now, in
   * the same tick (an element reading its own update back must not see a
   * stale one); without it, once the handle comes -- or never, then
   * ``undefined`` and a toast. ``key`` names the call: pressed again while
   * the first press waits, it joins that one instead of queueing a second
   * request (a paid action would be charged twice).
   */
  return useCallback(
    <T>(
      call: (sessionId: string) => T,
      key?: string
    ): T | Promise<T | undefined> => {
      if (latest.current) return call(latest.current);
      const joined = key ? pending.current.get(key) : undefined;
      if (joined) return joined as Promise<T | undefined>;
      const run = wait()
        .then((id) => (id && !gone.current ? call(id) : undefined))
        .finally(() => {
          if (key) pending.current.delete(key);
        });
      if (key) pending.current.set(key, run);
      return run;
    },
    [wait]
  );
}
