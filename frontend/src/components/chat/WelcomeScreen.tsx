import { cn, hasMessage } from '@/lib/utils';
import {
  MutableRefObject,
  useContext,
  useEffect,
  useMemo,
  useState
} from 'react';

import {
  ChainlitContext,
  FileSpec,
  useChatData,
  useChatMessages,
  useChatSession,
  useConfig
} from '@chainlit/react-client';

import AppElement from '@/components/AppElement';
import { Logo } from '@/components/Logo';
import { Markdown } from '@/components/Markdown';

import { useIsMobile } from '@/hooks/use-mobile';

import ComposerHint from './ComposerHint';
import MessageComposer from './MessageComposer';
import Starters from './Starters';

interface Props {
  fileSpec: FileSpec;
  onFileUpload: (payload: File[]) => void;
  onFileUploadError: (error: string) => void;
  autoScrollRef: MutableRefObject<boolean>;
}

/**
 * The runtime element the application drew its welcome screen with, while
 * that screen is up -- `undefined` once the chat has a message, or when the
 * application keeps the built-in screen.
 */
export function useWelcomeElement(): string | undefined {
  const { config } = useConfig();
  const { messages } = useChatMessages();
  const name = config?.ui?.welcome_element;
  return name && !hasMessage(messages) ? name : undefined;
}

export default function WelcomeScreen(props: Props) {
  const apiClient = useContext(ChainlitContext);
  const { config } = useConfig();
  const { chatProfile } = useChatSession();
  const { messages } = useChatMessages();
  const { composer } = useChatData();
  const [isVisible, setIsVisible] = useState(false);
  const welcomeElement = useWelcomeElement();
  const isMobile = useIsMobile();

  const chatProfiles = config?.chatProfiles;

  const allowHtml = config?.features?.unsafe_allow_html;
  const latex = config?.features?.latex;

  useEffect(() => {
    setIsVisible(true);
  }, []);

  // The face above the heading, or nothing. An app whose description already
  // says who is talking does not need a portrait repeating it, and the tier
  // that goes is only the picture — the profile's description stays, and with
  // it the heading the screen opens with.
  const showAvatar = config?.ui?.welcome_avatar !== false;

  // The picture and the words are two independent questions, and the screen
  // used to answer them as one: everything lived inside `if (icon)`, so a
  // profile that wrote a description and named no icon had it dropped on the
  // floor. That was already wrong and became visible the day the avatar could
  // be switched off — `icon` would have been a field an app was forced to set
  // and forbidden to show.
  const logo = useMemo(() => {
    const currentChatProfile =
      chatProfile && chatProfiles
        ? chatProfiles.find((cp) => cp.name === chatProfile)
        : undefined;
    const icon = currentChatProfile?.icon;

    // The profile's own face where it named one, the application's mark where
    // it did not — and neither once the app has said it wants no picture.
    const picture = !showAvatar ? null : icon ? (
      <img
        className="h-16 w-16 rounded-full"
        src={icon.startsWith('/public') ? apiClient.buildEndpoint(icon) : icon}
      />
    ) : (
      // No `mb-2` of its own any more: the wrapper below carries it, and the
      // two together would double the gap under a bare logo.
      <Logo className="w-[200px]" />
    );

    const description = currentChatProfile?.markdown_description ? (
      // A heading and, under it, the profile's own invitation. The heading
      // keeps the size markdown gives it and loses only the top margin it
      // would carry inside an article; every paragraph after it is the
      // subtitle's register — small, muted, centred — because a profile that
      // writes a second line means it to read as a subtitle and not as the
      // first paragraph of a document.
      <Markdown
        allowHtml={allowHtml}
        latex={latex}
        renderMarkdown={true}
        className="text-center [&_h1]:mt-0 [&_h2]:mt-0 [&_h2]:border-b-0 [&_h3]:mt-0 [&_h4]:mt-0 [&_div]:mt-1 [&_div]:text-sm [&_div]:leading-snug [&_div]:text-muted-foreground"
      >
        {currentChatProfile.markdown_description}
      </Markdown>
    ) : null;

    // Nothing at all, not an empty box: the screen's first tier is the
    // composer once there is neither a picture nor a word to put above it,
    // and the margin the wrapper would still draw around nothing is the whole
    // point of the switch.
    if (!picture && !description) return null;

    return (
      <div className="flex flex-col gap-2 mb-2 items-center">
        {picture}
        {description}
      </div>
    );
    // `showAvatar` is in the deps and not only in the body: the config
    // arrives over the wire, so it changes after the first render.
  }, [chatProfiles, chatProfile, showAvatar]);

  // The line under the composer, in the profile's own words: what pressing
  // Enter will do. The profile's hint is drawn only on the empty screen —
  // once the conversation has started the composer no longer needs
  // explaining. What the server said for this conversation wins over it,
  // `''` included: that is how an application takes the profile's line away.
  const profileHint = useMemo(
    () => chatProfiles?.find((cp) => cp.name === chatProfile)?.composer_hint,
    [chatProfiles, chatProfile]
  );
  const composerHint = composer?.hint ?? profileHint;

  if (hasMessage(messages)) return null;

  // The application's screen: its element above the composer and under it,
  // nothing of the built-in one. A phone keeps the composer in the footer
  // (`Chat` shows it there), so both halves stand above it.
  if (welcomeElement) {
    return (
      <div
        id="welcome-screen"
        className={cn(
          'welcome-screen flex w-full flex-col gap-5 pt-4 md:pt-12 transition-opacity duration-500 opacity-0',
          isVisible && 'opacity-100'
        )}
      >
        <AppElement
          id="welcome-top"
          name={welcomeElement}
          props={{ slot: 'top' }}
        />
        {isMobile ? null : (
          <div className="mx-auto w-full max-w-[760px]">
            <MessageComposer {...props} />
          </div>
        )}
        <AppElement
          id="welcome-bottom"
          name={welcomeElement}
          props={{ slot: 'bottom' }}
        />
      </div>
    );
  }

  return (
    // Centred by auto margins and not by `justify-center`, and with no
    // negative margin standing in for the header: a flex parent that centres
    // an item taller than itself overflows it in both directions, and the
    // half above the scroll container's top edge cannot be scrolled back to —
    // which is how the profile's avatar came to be cut off and the last
    // section to sit under the bottom edge. Auto margins collapse to nothing
    // once the content is the taller of the two, so the whole screen stays
    // reachable.
    <div
      id="welcome-screen"
      className={cn(
        'flex flex-col gap-4 w-full my-auto items-center welcome-screen mx-auto transition-opacity duration-500 opacity-0 delay-100',
        isVisible && 'opacity-100'
      )}
    >
      {logo}
      <MessageComposer {...props} />
      {composerHint ? (
        <ComposerHint className="-mt-2">{composerHint}</ComposerHint>
      ) : null}
      <Starters />
    </div>
  );
}
