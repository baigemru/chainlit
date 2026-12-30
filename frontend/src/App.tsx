import { requiredEnvPresent } from '@/lib/userEnv';
import { cn } from '@/lib/utils';
import { useEffect } from 'react';
import { RouterProvider } from 'react-router-dom';
import { useRecoilValue } from 'recoil';
import { router } from 'router';
import { toast } from 'sonner';

import {
  useAuth,
  useChatData,
  useChatSession,
  useConfig
} from '@chainlit/react-client';

import { ThemeProvider } from './components/ThemeProvider';
import { Loader } from '@/components/Loader';
import { useTranslation } from '@/components/i18n/Translator';
import { Toaster } from '@/components/ui/sonner';

import { pickDefaultProfile, useDeviceKey } from '@/hooks/use-mobile';
import { setAppPages } from '@/hooks/useOpenHref';
import { OPEN_ELSEWHERE } from '@/hooks/useSessionHandle';

import { userEnvState } from 'state/user';

declare global {
  interface Window {
    theme?: {
      light: Record<string, string>;
      dark: Record<string, string>;
    };
  }
}

function App() {
  const { config } = useConfig();

  const { isAuthenticated, data, isReady } = useAuth();
  const userEnv = useRecoilValue(userEnvState);
  const { attach, descriptor, chatProfile, setChatProfile } = useChatSession();
  const { superseded } = useChatData();
  const { t } = useTranslation();
  const device = useDeviceKey();

  const configLoaded = !!config;

  useEffect(
    () => setAppPages(config?.ui?.pages?.map((page) => page.path)),
    [config]
  );

  // The server reads the profile out of `hello` and a session is born with
  // it, so the first handshake must not go out before one is chosen.
  const chatProfileOk = configLoaded
    ? config.chatProfiles.length
      ? !!chatProfile
      : true
    : false;

  // A session is born with its `user_env` and never reads it again, so the
  // keys the app requires have to be typed before the first handshake goes
  // out. Re-attaching once they are only refreshes the payload of a
  // connection that is already up.
  const userEnvOk = configLoaded
    ? requiredEnvPresent(config.userEnv, userEnv)
    : false;

  // The whole connection policy: when the app is ready to talk, say which
  // session it is talking about. Attaching is idempotent, so this effect
  // states an intent rather than performing a transition.
  useEffect(() => {
    if (!isAuthenticated || !isReady || !chatProfileOk || !userEnvOk) {
      return;
    }

    attach(descriptor, { userEnv, device });
  }, [
    userEnv,
    isAuthenticated,
    attach,
    descriptor,
    isReady,
    chatProfileOk,
    userEnvOk,
    device
  ]);

  // Close 4409: the session was taken over by another connection. Nothing is
  // broken and nothing is lost — this window simply no longer speaks for the
  // conversation, and the composer is already locked because of it.
  useEffect(() => {
    if (!superseded) return;
    toast.info(t(OPEN_ELSEWHERE), { id: OPEN_ELSEWHERE });
  }, [superseded, t]);

  useEffect(() => {
    if (
      !configLoaded ||
      !config ||
      !config.chatProfiles?.length ||
      chatProfile
    ) {
      return;
    }

    // Two hubs now claim `default`, one per device; the device decides which
    // of them this window boots into.
    setChatProfile(pickDefaultProfile(config.chatProfiles, device));
  }, [configLoaded, config, chatProfile, device, setChatProfile]);

  if (!configLoaded && isAuthenticated) return null;

  return (
    <ThemeProvider
      storageKey="vite-ui-theme"
      defaultTheme={data?.default_theme}
    >
      <Toaster richColors className="toast" position="top-right" />

      <RouterProvider router={router} />

      <div
        className={cn(
          'bg-[hsl(var(--background))] flex items-center justify-center fixed size-full p-2 top-0',
          isReady && 'hidden'
        )}
      >
        <Loader className="!size-6" />
      </div>
    </ThemeProvider>
  );
}

export default App;
