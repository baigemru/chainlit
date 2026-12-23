import {
  IAction,
  type IStep,
  useChatMessages,
  useConfig
} from '@chainlit/react-client';

import CopyButton from '@/components/CopyButton';

import MessageActions from './Actions';
import { DebugButton } from './DebugButton';
import { FeedbackButtons } from './FeedbackButtons';

interface Props {
  message: IStep;
  actions: IAction[];
  run?: IStep;
  contentRef?: React.RefObject<HTMLDivElement>;
}

const MessageButtons = ({ message, actions, run, contentRef }: Props) => {
  const { config } = useConfig();
  const { firstInteraction } = useChatMessages();

  const isUser = message.type === 'user_message';
  const isAsk = message.waitForAnswer;
  const hasContent = !!message.output;
  const showCopyButton = !!run && hasContent && !isUser && !isAsk;

  const messageActions = actions.filter((a) => a.forId === message.id);

  const showDebugButton =
    !!config?.debugUrl && !!message.threadId && !!firstInteraction && !!run;

  const show = showCopyButton || showDebugButton || messageActions?.length;

  if (!show || message.streaming) {
    return null;
  }

  // Copy and debug both want the run: the icons are the scored answer's.
  const showTools = !!run;

  // Two rows, never one: the app's buttons are the chat's next step, the
  // icons (copy, thumbs, debug) are about the message itself. Side by side a
  // command reads as one of the icons and the icons as part of the command.
  return (
    <div className="flex flex-col gap-1.5 max-w-full">
      {messageActions.length ? (
        <MessageActions actions={messageActions} />
      ) : null}
      {showTools ? (
        <div className="-ml-1.5 flex items-center" data-testid="message-tools">
          {showCopyButton ? (
            <CopyButton content={message.output} contentRef={contentRef} />
          ) : null}
          {run ? <FeedbackButtons message={run} /> : null}
          {showDebugButton ? (
            <DebugButton debugUrl={config.debugUrl!} step={message} />
          ) : null}
        </div>
      ) : null}
    </div>
  );
};

export { MessageButtons };
