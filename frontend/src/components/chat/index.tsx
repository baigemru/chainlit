import { useCallback, useEffect, useMemo, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useSetRecoilState } from 'recoil';
import { toast } from 'sonner';
import { v4 as uuidv4 } from 'uuid';

import {
  threadHistoryState,
  useAuth,
  useChatData,
  useChatInteract,
  useChatMessages,
  useConfig
} from '@chainlit/react-client';

import Alert from '@/components/Alert';
import SidebarHandle from '@/components/SidebarHandle';
import { TaskList } from '@/components/Tasklist';
import ComposerArtifactsBar from '@/components/artifacts/ComposerArtifactsBar';
import { Translator } from 'components/i18n';
import { useTranslation } from 'components/i18n/Translator';

import { useIsMobile } from '@/hooks/use-mobile';
import { useUpload } from '@/hooks/useUpload';
import { useLayoutMaxWidth } from 'hooks/useLayoutMaxWidth';

import { IAttachment, attachmentsState } from 'state/chat';

import { ErrorBoundary } from '../ErrorBoundary';
import ChatFooter from './Footer';
import MessagesContainer from './MessagesContainer';
import ScrollContainer from './ScrollContainer';
import WelcomeScreen, { useWelcomeElement } from './WelcomeScreen';

const Chat = () => {
  const { user } = useAuth();
  const { config } = useConfig();
  const setAttachments = useSetRecoilState(attachmentsState);
  const setThreads = useSetRecoilState(threadHistoryState);

  const autoScrollRef = useRef(true);
  const { error, disabled } = useChatData();
  const { uploadFile } = useChatInteract();
  const uploadFileRef = useRef(uploadFile);
  const navigate = useNavigate();
  const isMobile = useIsMobile();

  // Update file upload MIME types to use standard format following Mozilla's guidelines: @see https://developer.mozilla.org/en-US/docs/Web/HTML/Element/input/file#unique_file_type_specifiers
  // Instead of using '*/*' which may cause MIME type warnings, we specify exact MIME type categories:
  // - 'application/*' - for general files
  // - 'audio/*' - for audio files
  // - 'image/*' - for image files
  // - 'text/*' - for text files
  // - 'video/*' - for video files
  // This provides better type safety and clearer file type expectations.
  const fileSpec = useMemo(
    () => ({
      maxSizeMb: config?.features?.spontaneous_file_upload?.max_size_mb || 500,
      maxFiles: config?.features?.spontaneous_file_upload?.max_files || 20,
      accept: config?.features?.spontaneous_file_upload?.accept || {
        'application/*': [], // All application files
        'audio/*': [], // All audio files
        'image/*': [], // All image files
        'text/*': [], // All text files
        'video/*': [] // All video files
      }
    }),
    [config]
  );

  const { t } = useTranslation();
  const chatMaxWidth = useLayoutMaxWidth();
  // The application's own welcome screen is a page, not a column of chat:
  // it gets the work area's width until the first message arrives.
  const welcome = useWelcomeElement();
  const layoutMaxWidth = welcome ? 'min(1112px, 100vw)' : chatMaxWidth;

  useEffect(() => {
    uploadFileRef.current = uploadFile;
  }, [uploadFile]);

  const onFileUpload = useCallback(
    (payloads: File[]) => {
      const attachements: IAttachment[] = payloads.map((file) => {
        const id = uuidv4();

        const { xhr, promise } = uploadFileRef.current(file, (progress) => {
          setAttachments((prev) =>
            prev.map((attachment) => {
              if (attachment.id === id) {
                return {
                  ...attachment,
                  uploadProgress: progress
                };
              }
              return attachment;
            })
          );
        });

        promise
          .then((res) => {
            setAttachments((prev) =>
              prev.map((attachment) => {
                if (attachment.id === id) {
                  return {
                    ...attachment,
                    // Update with the server ID
                    serverId: res.id,
                    uploaded: true,
                    uploadProgress: 100,
                    cancel: undefined
                  };
                }
                return attachment;
              })
            );
          })
          .catch((error) => {
            toast.error(
              `${t('chat.fileUpload.errors.failed')} ${file.name}: ${
                typeof error === 'object' && error !== null
                  ? (error.message ?? error)
                  : error
              }`
            );
            setAttachments((prev) =>
              prev.filter((attachment) => attachment.id !== id)
            );
          });

        return {
          id,
          type: file.type,
          name: file.name,
          size: file.size,
          uploadProgress: 0,
          file,
          cancel: () => {
            toast.info(`${t('chat.fileUpload.errors.cancelled')} ${file.name}`);
            xhr.abort();
            setAttachments((prev) =>
              prev.filter((attachment) => attachment.id !== id)
            );
          },
          remove: () => {
            setAttachments((prev) =>
              prev.filter((attachment) => attachment.id !== id)
            );
          }
        };
      });
      setAttachments((prev) => prev.concat(attachements));
    },
    [uploadFile]
  );

  const onFileUploadError = useCallback(
    (error: string) => toast.error(error),
    [toast]
  );

  const upload = useUpload({
    spec: fileSpec,
    onResolved: onFileUpload,
    onError: onFileUploadError,
    options: { noClick: true }
  });

  const { threadId } = useChatMessages();

  useEffect(() => {
    const currentPage = new URL(window.location.href);
    if (
      user &&
      config?.dataPersistence &&
      threadId &&
      currentPage.pathname === '/'
    ) {
      navigate(`/thread/${threadId}`);
    } else {
      setThreads((prev) => ({
        ...prev,
        currentThreadId: threadId
      }));
    }
  }, []);

  const enableAttachments =
    !disabled && config?.features?.spontaneous_file_upload?.enabled;
  return (
    <div
      {...(enableAttachments
        ? upload.getRootProps({ className: 'dropzone' })
        : {})}
      // Disable the onFocus and onBlur events in react-dropzone to avoid interfering with child trigger events
      onBlur={undefined}
      onFocus={undefined}
      className="flex w-full h-full flex-col relative"
    >
      {enableAttachments ? (
        <input id="#upload-drop-input" {...upload.getInputProps()} />
      ) : null}

      {error ? (
        <div className="w-full mx-auto my-2">
          <Alert className="mx-2" id="session-error" variant="error">
            <Translator path="common.status.error.serverConnection" />
          </Alert>
        </div>
      ) : null}
      <ErrorBoundary>
        <ScrollContainer
          autoScrollUserMessage={config?.features?.user_message_autoscroll}
          autoScrollAssistantMessage={
            config?.features?.assistant_message_autoscroll
          }
          assistantMessageAnchor={config?.features?.assistant_message_anchor}
          autoScrollRef={autoScrollRef}
        >
          <div
            className="flex flex-col mx-auto w-full flex-grow p-4"
            style={{
              maxWidth: layoutMaxWidth
            }}
          >
            <TaskList isMobile={true} />
            <WelcomeScreen
              fileSpec={fileSpec}
              onFileUpload={onFileUpload}
              onFileUploadError={onFileUploadError}
              autoScrollRef={autoScrollRef}
            />
            <MessagesContainer navigate={navigate} />
          </div>
        </ScrollContainer>
        {/* Desktop: a third of the way down the feed, outside the scroller
            so it stays on the edge while the messages move under it. */}
        {isMobile ? null : <SidebarHandle className="top-[30%]" />}
        {/* The address chip and the limit bar: live chat only, like the
            handle -- a shared transcript has no session to address. Its own
            column over the composer's, with the composer's gutters, so the
            chip starts where the field does. On a phone the right gutter is
            wider: the handle below hangs up into this strip at the screen's
            edge, and the chip keeps clear of it, the two side by side. */}
        <div
          className="mx-auto w-full px-4 max-md:pl-2 max-md:pr-8"
          style={{
            maxWidth: layoutMaxWidth
          }}
        >
          <ComposerArtifactsBar />
        </div>
        <div className="relative w-full">
          {/* Phone: on top of the composer, at the screen's edge -- a grown
              textarea or an attachment strip pushes it up with them, and so
              it sits beside the chip strip above rather than over it. */}
          {isMobile ? <SidebarHandle className="bottom-full mb-3" /> : null}
          <div
            // Tighter gutters below `md`, where the composer is a pill and the
            // desktop p-4 would frame it in more padding than it is tall. The
            // bottom one takes the larger of that gutter and the safe-area inset:
            // installed on iOS there is no browser chrome, and the home indicator
            // would otherwise sit on the pill. In a browser tab `env()` is 0, so
            // `max()` keeps the plain 0.5rem and nothing moves.
            className="flex flex-col mx-auto w-full p-4 pt-0 max-md:px-2 max-md:pb-[max(0.5rem,env(safe-area-inset-bottom))]"
            style={{
              maxWidth: layoutMaxWidth
            }}
          >
            <ChatFooter
              // On a phone the application's welcome screen leaves the
              // composer where the chat keeps it, at the foot of the screen.
              showIfEmptyThread={isMobile && !!welcome}
              fileSpec={fileSpec}
              onFileUpload={onFileUpload}
              onFileUploadError={onFileUploadError}
              autoScrollRef={autoScrollRef}
            />
          </div>
        </div>
      </ErrorBoundary>
    </div>
  );
};

export default Chat;
