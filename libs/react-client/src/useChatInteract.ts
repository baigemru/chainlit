import { useCallback, useContext } from 'react';
import { useRecoilCallback, useRecoilValue, useSetRecoilState } from 'recoil';
import {
  EMPTY_ARTIFACTS,
  IArtifactAddress,
  artifactsSessionState,
  artifactsState
} from 'src/artifactsState';
import { composerState } from 'src/composerState';
import {
  acceptingState,
  actionState,
  askUserState,
  currentThreadIdState,
  elementSidebarNewsState,
  elementSidebarState,
  elementState,
  firstUserInteraction,
  loadingState,
  messagesState,
  protocolErrorState,
  sessionDescriptorState,
  sessionIdState,
  tasklistState,
  threadIdToResumeState,
  threadResumedState
} from 'src/state';
import { IFileRef, IStep } from 'src/types';
import { addMessage } from 'src/utils/message';
import { toWireStep } from 'src/utils/wire';
import { v4 as uuidv4 } from 'uuid';

import { ChainlitContext, useChatTransport } from './context';
import type { SessionDescriptor } from './transport';

type PartialBy<T, K extends keyof T> = Omit<T, K> & Partial<Pick<T, K>>;

export interface SendMessageOptions {
  /**
   * What the message is about. Leave it out and the thread's address at the
   * moment of sending goes with it; pass one -- a custom element that knows
   * its artifact -- and it wins over the thread's address; pass `null` to
   * send about nothing in particular. `undefined` is "left out", so a
   * caller can pass `{ address: props.address }` without dropping it.
   */
  address?: IArtifactAddress | null;
}

/**
 * The address as the wire spells it, or nothing.
 *
 * Exported for the tests: which address goes out is the whole of this
 * client's say in what a message is about. The server checks it against its
 * model and drops an `aid` it does not know -- but it never substitutes its
 * own, because the address that counts is the one the client held when the
 * person pressed Enter, not the one a frame still in flight was about to
 * put there.
 */
export const messageAddress = (
  options: SendMessageOptions,
  active: IArtifactAddress | null
): IArtifactAddress | undefined => {
  const address = options.address !== undefined ? options.address : active;
  if (!address) return undefined;
  return {
    topic: address.topic,
    ...(address.aid ? { aid: address.aid } : {})
  };
};

const useChatInteract = () => {
  const client = useContext(ChainlitContext);
  const transport = useChatTransport();
  const askUser = useRecoilValue(askUserState);
  const sessionId = useRecoilValue(sessionIdState);

  const setDescriptor = useSetRecoilState(sessionDescriptorState);
  const setSessionId = useSetRecoilState(sessionIdState);

  const setFirstUserInteraction = useSetRecoilState(firstUserInteraction);
  const setThreadResumed = useSetRecoilState(threadResumedState);
  const setLoading = useSetRecoilState(loadingState);
  const setAccepting = useSetRecoilState(acceptingState);
  const setMessages = useSetRecoilState(messagesState);
  const setElements = useSetRecoilState(elementState);
  const setTasklists = useSetRecoilState(tasklistState);
  const setActions = useSetRecoilState(actionState);
  const setIdToResume = useSetRecoilState(threadIdToResumeState);
  const setElementSidebar = useSetRecoilState(elementSidebarState);
  const setElementSidebarNews = useSetRecoilState(elementSidebarNewsState);
  const setComposer = useSetRecoilState(composerState);
  const setArtifacts = useSetRecoilState(artifactsState);
  const setArtifactsSession = useSetRecoilState(artifactsSessionState);
  const setCurrentThreadId = useSetRecoilState(currentThreadIdState);
  const setAskUser = useSetRecoilState(askUserState);
  const setProtocolError = useSetRecoilState(protocolErrorState);

  /**
   * Leave this session behind and start another one.
   *
   * The successor is minted in a single write, so the connect effect never
   * sees a half-built one: `next` names the parts the caller has an opinion
   * about — the thread the new session resumes, the profile it switches to —
   * and the rest is fresh.
   */
  const clear = useCallback(
    (next: Partial<SessionDescriptor> = {}) => {
      // The server's cue to tear the session down and give the thread up, not
      // just to cancel its work: a session left alive on that thread would be
      // handed straight back the next time the thread is opened, as an empty
      // screen instead of the resume from the database.
      transport.send({ t: 'session.clear' });
      // Relinquished right away rather than left for the attach that follows
      // to close: until the new descriptor is attached, frames arriving on
      // the old socket would land in a chat that has already been wiped.
      // `detach` also forgets the descriptor, which is what makes two clears
      // in a row two connections even when both name the same (or no) thread.
      transport.detach();
      setDescriptor((old) => ({
        chatProfile: next.chatProfile ?? old.chatProfile,
        threadId: next.threadId
      }));
      // The handle dies with the session it addressed. Left behind, a click
      // made before the successor's `session.ready` would call an action on
      // the session this one is abandoning.
      setSessionId(undefined);
      // The old session is gone; a lingering ask would hold a dead callback
      // (and possibly an awaitingReply lock) forever.
      setAskUser(undefined);
      setFirstUserInteraction(undefined);
      setThreadResumed(false);
      setProtocolError(undefined);
      setMessages([]);
      setElements([]);
      setTasklists([]);
      setActions([]);
      // Back to the default, not to `undefined`: the panel is a state,
      // and every reader below it is reading one.
      setElementSidebar({ slots: [], active: null, visible: false, rev: 0 });
      // And no flash left over from it: until the successor's first frame
      // the handle would otherwise glow over an empty chat, and for good if
      // that frame never comes. `pulse` is kept so the next flash restarts.
      setElementSidebarNews((news) => ({ ...news, hot: false, title: '' }));
      // The successor's replay states its own composer; until it lands, the
      // words of the conversation just left must not sit over the new one.
      setComposer({});
      // The tree and its address belong to the thread just left: the first
      // message of a new chat must not go out with the hint "about T2", nor
      // the composer keep the old topic's placeholder. The session record is
      // forgotten, so the successor's first frame is known as its first.
      setArtifacts(EMPTY_ARTIFACTS);
      setArtifactsSession(undefined);
      setCurrentThreadId(undefined);
    },
    [
      transport,
      setDescriptor,
      setSessionId,
      setAskUser,
      setFirstUserInteraction,
      setThreadResumed,
      setProtocolError,
      setMessages,
      setElements,
      setTasklists,
      setActions,
      setElementSidebar,
      setElementSidebarNews,
      setComposer,
      setArtifacts,
      setArtifactsSession,
      setCurrentThreadId
    ]
  );

  // A Recoil callback rather than a `useCallback` over the atom's value:
  // the address is the one held *now*, at the press of Enter, and a value
  // captured on the last render would be one frame behind an agent's switch
  // that has already landed.
  const sendMessage = useRecoilCallback(
    ({ snapshot }) =>
      (
        message: PartialBy<IStep, 'createdAt' | 'id'>,
        fileReferences: IFileRef[] = [],
        options: SendMessageOptions = {}
      ) => {
        if (!message.id) {
          message.id = uuidv4();
        }
        if (!message.createdAt) {
          message.createdAt = new Date().toISOString();
        }
        setMessages((oldMessages) => addMessage(oldMessages, message as IStep));

        const active = (
          snapshot.getLoadable(artifactsState).valueMaybe() ?? EMPTY_ARTIFACTS
        ).active;
        const address = messageAddress(options, active);
        transport.send({
          t: 'message.send',
          message: toWireStep(message as IStep),
          fileReferences,
          ...(address ? { address } : {})
        });
      },
    [transport, setMessages]
  );

  const replyMessage = useCallback(
    (message: IStep) => {
      if (askUser) {
        // A reply is already in flight for this ask; a re-emitted ask
        // (reconnect) resets the flag and re-enables the composer.
        if (askUser.awaitingReply) return;
        if (askUser.parentId) message.parentId = askUser.parentId;
        setMessages((oldMessages) => addMessage(oldMessages, message));
        askUser.callback(message);
      }
    },
    [askUser]
  );

  const stopTask = useCallback(() => {
    setMessages((oldMessages) =>
      oldMessages.map((m) => {
        m.streaming = false;
        return m;
      })
    );

    setLoading(false);
    // Stop cancels background work too, so the composer is open either way:
    // set it here rather than wait for the server's own resync, for the same
    // optimism the line above is written in.
    setAccepting(true);

    transport.send({ t: 'stop' });
  }, [transport, setLoading, setAccepting, setMessages]);

  const uploadFile = useCallback(
    (file: File, onProgress: (progress: number) => void, parentId?: string) => {
      if (!sessionId) {
        // No session to upload into: a drop onto a chat that is being
        // replaced, before its `session.ready` names the handle. Reported as
        // a failed upload rather than thrown, because both callers build
        // their attachment list inside a `map` and already `.catch` this
        // promise -- a throw would come out of a click handler instead, half
        // a list built.
        return {
          xhr: new XMLHttpRequest(),
          promise: Promise.reject(new Error('No live session to upload to'))
        };
      }
      return client.uploadFile(file, onProgress, sessionId, parentId);
    },
    [client, sessionId]
  );

  return {
    uploadFile,
    clear,
    replyMessage,
    sendMessage,
    stopTask,
    setIdToResume
  };
};

export { useChatInteract };
