import { useCallback } from 'react';

import { useChatInteract, useConfig } from '@chainlit/react-client';

import { getDeviceKey, pickDefaultProfile } from '@/hooks/use-mobile';
import { useResetKeptTranscript } from '@/hooks/useParentThread';

/**
 * Start a new chat: what the header's button does once the user has said yes.
 *
 * Its own hook because two buttons do it -- the header's `NewChat` and the
 * limit bar over the composer -- and a second copy is how they would drift:
 * the day one of them forgot the kept transcripts or the default profile, a
 * new chat started from the limit would open on the old chat's profile with
 * its parent's messages still on screen.
 *
 * No dialog and no sheet here. Whether to confirm is the button's question
 * (the limit bar never asks: the old chat stays in the history, and the bar
 * exists to send the user on), and closing the mobile sheet is only the
 * concern of a button that lives inside it -- `useSidebar` throws outside
 * its provider, and a hook every caller has to wrap in one is a trap.
 */
export function useStartNewChat(navigate?: (to: string) => void) {
  const { clear } = useChatInteract();
  const { config } = useConfig();
  const resetKeptTranscript = useResetKeptTranscript();

  return useCallback(() => {
    // A new chat blanks the screen; transcripts kept by returns to a
    // parent thread would otherwise linger above it.
    resetKeptTranscript();
    // A new chat opens where the config says it should, not wherever the
    // last one ended up. The device is read here rather than subscribed to:
    // this is a click, and the answer only matters at this instant.
    const fallback = pickDefaultProfile(
      config?.chatProfiles ?? [],
      getDeviceKey()
    );
    // One descriptor write, so the connect effect never sees a session that
    // is half new chat and half old profile.
    clear(fallback ? { chatProfile: fallback } : {});
    navigate?.('/');
  }, [clear, config, navigate, resetKeptTranscript]);
}
