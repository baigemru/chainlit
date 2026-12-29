import { MessageContext } from '@/contexts/MessageContext';
import { ReadOnlyContext } from '@/contexts/ReadOnlyContext';
import { useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation, useNavigate } from 'react-router-dom';
import { useRecoilValue } from 'recoil';
import { toast } from 'sonner';

import {
  ChainlitContext,
  IAction,
  IFeedback,
  IMessageElement,
  IStep,
  IThread,
  nestMessages,
  sessionIdState,
  useApi,
  useConfig,
  useElementSidebar
} from '@chainlit/react-client';

import { useLayoutMaxWidth } from 'hooks/useLayoutMaxWidth';

import { ErrorBoundary } from './ErrorBoundary';
import { Loader } from './Loader';
import SidebarHandle from './SidebarHandle';
import { Messages } from './chat/Messages';

type Props = {
  id: string;
};

const ReadOnlyThread = ({ id }: Props) => {
  const { config } = useConfig();
  const location = useLocation();
  const isSharedRoute = location.pathname.startsWith('/share/');
  const {
    data: thread,
    error: threadError,
    isLoading
  } = useApi<IThread>(
    id
      ? isSharedRoute
        ? `/project/share/${id}`
        : `/project/thread/${id}`
      : null,
    {
      revalidateOnFocus: false
    }
  );
  const navigate = useNavigate();
  const { dispatch } = useElementSidebar();
  const [steps, setSteps] = useState<IStep[]>([]);
  const apiClient = useContext(ChainlitContext);
  const { t } = useTranslation();
  const layoutMaxWidth = useLayoutMaxWidth();
  const sessionId = useRecoilValue(sessionIdState);

  useEffect(() => {
    if (!thread) {
      setSteps([]);
      return;
    }
    setSteps(thread.steps);
  }, [thread]);

  useEffect(() => {
    if (threadError) {
      navigate('/');
      toast.error('Failed to load thread: ' + threadError.message);
    }
  }, [threadError]);

  const onFeedbackUpdated = useCallback(
    async (message: IStep, onSuccess: () => void, feedback: IFeedback) => {
      if (!sessionId) {
        // No live session to attribute the vote to. The handle arrives with
        // `session.ready` and is dropped by `clear()`, so a click in the gap
        // would address the session that was just abandoned.
        toast.error('Updating');
        return;
      }
      toast.promise(apiClient.setFeedback(feedback, sessionId), {
        loading: 'Updating',
        success: (res) => {
          setSteps((prev) =>
            prev.map((step) => {
              if (step.id === message.id) {
                return {
                  ...step,
                  feedback: {
                    ...feedback,
                    id: res.feedbackId
                  }
                };
              }
              return step;
            })
          );

          onSuccess();
          return 'Feedback updated!';
        },
        error: (err) => {
          return <span>{err.message}</span>;
        }
      });
    },
    [setSteps]
  );

  const onFeedbackDeleted = useCallback(
    async (message: IStep, onSuccess: () => void, feedbackId: string) => {
      toast.promise(apiClient.deleteFeedback(feedbackId), {
        loading: t('chat.messages.feedback.status.updating'),
        success: () => {
          setSteps((prev) =>
            prev.map((step) => {
              if (step.id === message.id) {
                return {
                  ...step,
                  feedback: undefined
                };
              }
              return step;
            })
          );

          onSuccess();
          return t('chat.messages.feedback.status.updated');
        },
        error: (err) => {
          return <span>{err.message}</span>;
        }
      });
    },
    [setSteps]
  );

  const onElementRefClick = useCallback(
    (element: IMessageElement) => {
      if (element.display === 'side') {
        // Local, never sent. This transcript comes from the REST record of a
        // thread the live session has never been in, so its element ids mean
        // nothing to the server -- a `sidebar.user preview` would come back
        // refused, and the refusal is a full state that would wipe the panel
        // this click just filled.
        dispatch({ op: 'preview', element }, { local: true });
        return;
      }

      let path = `/element/${element.id}`;

      if (element.threadId) {
        path += `?thread=${element.threadId}`;
      }

      return navigate(element.display === 'page' ? path : '#');
    },
    [dispatch, navigate]
  );

  const onError = useCallback((error: string) => toast.error(error), [toast]);

  // Straight off the REST record, so the persisted urls are app-relative and
  // must be pointed at the api endpoint before a component renders them.
  // Memoized because `Content` compares its `elements` prop by identity: a
  // fresh array every render would defeat that memo for the whole transcript.
  const elements = useMemo(
    () =>
      (thread?.elements || []).map((element) => ({
        ...element,
        url: apiClient.resolveElementUrl(element.url)
      })),
    [thread, apiClient]
  );
  const actions: IAction[] = [];
  const messages = nestMessages(steps);

  const memoizedContext = useMemo(() => {
    return {
      allowHtml: config?.features?.unsafe_allow_html,
      latex: config?.features?.latex,
      renderMarkdown: config?.features?.user_message_markdown,
      editable: false,
      loading: false,
      showFeedbackButtons: !!config?.dataPersistence,
      uiName: config?.ui?.name || '',
      cot: config?.ui?.cot || 'hidden',
      cotDisplay: config?.ui?.cot_display || 'list',
      showStepDetails: config?.ui?.show_step_details ?? true,
      onElementRefClick,
      onError,
      onFeedbackUpdated,
      onFeedbackDeleted
    };
  }, [
    config?.ui?.name,
    config?.ui?.cot,
    config?.ui?.cot_display,
    config?.ui?.show_step_details,
    config?.features?.unsafe_allow_html,
    config?.features?.latex,
    config?.features?.user_message_markdown,
    config?.dataPersistence,
    onElementRefClick,
    onError,
    onFeedbackUpdated,
    onFeedbackDeleted
  ]);

  if (!isSharedRoute && isLoading) {
    return (
      <div className="flex flex-col h-full w-full items-center justify-center">
        <Loader className="!size-6" />
      </div>
    );
  }

  if (!isSharedRoute && !thread) {
    return null;
  }

  return (
    <div className="relative flex min-h-0 w-full flex-grow flex-col">
      <div className="flex w-full flex-col flex-grow relative overflow-y-auto">
        <ErrorBoundary>
          <ReadOnlyContext.Provider value={true}>
            <MessageContext.Provider value={memoizedContext}>
              <div
                className="flex flex-col mx-auto w-full flex-grow p-4"
                style={{
                  maxWidth: layoutMaxWidth
                }}
              >
                <Messages
                  indent={0}
                  messages={messages}
                  elements={elements as any}
                  actions={actions}
                />
              </div>
            </MessageContext.Provider>
          </ReadOnlyContext.Provider>
        </ErrorBoundary>
      </div>
      <SidebarHandle closeOnly className="top-[30%]" />
    </div>
  );
};

export { ReadOnlyThread };
