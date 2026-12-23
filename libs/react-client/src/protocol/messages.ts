// Generated from backend/chainlit/protocol by scripts/gen_protocol_types.py.
// Do not edit: run `python scripts/gen_protocol_types.py` in backend/ instead.
//
// `ServerMsg` and `ClientMsg` are discriminated on `t`, so a switch over it
// narrows to one branch and a missing case is a compile error.

export interface AccountBadge {
  t: 'account.badge';
  count: number;
}

export interface Action {
  id: string;
  name: string;
  payload?: Record<string, unknown>;
  label?: string;
  tooltip?: string;
  icon?: string | null;
  forId?: string | null;
  variant?: 'chip' | 'default' | 'primary' | 'secondary';
  disabled?: boolean;
}

export interface ActionAdd {
  t: 'action.add';
  action: Action;
}

export interface ActionRemove {
  t: 'action.remove';
  id: string;
}

export interface ArtifactAddress {
  topic: string;
  aid?: string | null;
}

export interface ArtifactCard {
  kindLabel?: string;
  progress?: number | null;
  progressText?: string;
  facts?: ArtifactFact[];
  thumbs?: ArtifactThumb[];
  more?: number;
  actions?: Action[];
}

export interface ArtifactCount {
  used?: number;
  max?: number | null;
}

export interface ArtifactFact {
  label: string;
  value: string;
}

export interface ArtifactLimits {
  topics?: ArtifactCount;
  searches?: ArtifactCount;
  artifacts?: ArtifactCount;
}

export interface ArtifactNode {
  id: string;
  topic: string;
  kind: string;
  title: string;
  parent?: string | null;
  status?: 'failed' | 'partial' | 'ready' | 'running';
  summary?: string;
  slot?: string | null;
  badge?: string | null;
  created?: string | null;
  card?: null | ArtifactCard;
  cardStep?: string | null;
}

export interface ArtifactThumb {
  url: string;
  price?: string;
  label?: string;
}

export interface ArtifactTopic {
  id: string;
  title: string;
  related?: string[];
}

export interface ArtifactsState {
  t: 'artifacts.state';
  topics?: ArtifactTopic[];
  artifacts?: ArtifactNode[];
  active?: null | ArtifactAddress;
  limits?: null | ArtifactLimits;
  rev?: number;
}

export interface ArtifactsUser {
  t: 'artifacts.user';
  op: 'open' | 'select';
  topic?: string | null;
  aid?: string | null;
  rev?: number;
}

export interface AskActionReply {
  kind: 'action';
  action: Action;
}

export interface AskActionSpec {
  type: 'action';
  stepId: string;
  timeout?: number;
  keys?: string[];
}

export interface AskElementReply {
  kind: 'element';
  submitted?: boolean;
  props?: Record<string, unknown>;
}

export interface AskElementSpec {
  type: 'element';
  stepId: string;
  timeout?: number;
  elementId?: string;
}

export interface AskEnd {
  t: 'ask.end';
  stepId: string;
  reason?: 'answered' | 'cancelled' | 'stale' | 'superseded' | 'timeout';
}

export interface AskFileReply {
  kind: 'file';
  files?: FileRef[];
}

export interface AskFileSpec {
  type: 'file';
  stepId: string;
  timeout?: number;
  accept?: string[] | Record<string, string[]>;
  maxFiles?: number;
  maxSizeMb?: number;
}

export interface AskReply {
  t: 'ask.reply';
  stepId: string;
  value: AskTextReply | AskFileReply | AskActionReply | AskElementReply;
}

export interface AskStart {
  t: 'ask.start';
  spec: AskTextSpec | AskFileSpec | AskActionSpec | AskElementSpec;
  step: Step;
}

export interface AskTextReply {
  kind: 'text';
  step: Step;
}

export interface AskTextSpec {
  type: 'text';
  stepId: string;
  timeout?: number;
}

export interface AudioElement {
  type: 'audio';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
  autoPlay?: boolean;
}

export interface ComposerState {
  t: 'composer.state';
  placeholder?: string | null;
  hint?: string | null;
}

export interface CustomElement {
  type: 'custom';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
  props?: Record<string, unknown>;
}

export interface DataframeElement {
  type: 'dataframe';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
}

export interface ElementRemove {
  t: 'element.remove';
  id: string;
}

export interface ElementUpsert {
  t: 'element.upsert';
  element:
    | ImageElement
    | TextElement
    | PdfElement
    | AudioElement
    | VideoElement
    | FileElement
    | PlotlyElement
    | DataframeElement
    | CustomElement
    | TasklistElement;
}

export interface Error {
  t: 'error';
  code: string;
  message?: string;
  detail?: Record<string, unknown> | null;
  fatal?: boolean;
}

export interface Feedback {
  value: 0 | 1;
  forId: string;
  id?: string | null;
  threadId?: string | null;
  comment?: string | null;
}

export interface FileElement {
  type: 'file';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
}

export interface FileRef {
  id: string;
}

export interface Heartbeat {
  t: 'hb';
  seq?: number;
}

export interface HeartbeatAck {
  t: 'hb.ack';
  seq?: number;
}

export interface Hello {
  t: 'hello';
  clientType?: 'discord' | 'slack' | 'teams' | 'webapp';
  device?: 'mobile' | 'pc' | null;
  threadId?: string | null;
  chatProfile?: string | null;
  userEnv?: Record<string, string>;
  pageLoad?: boolean;
  protocolVersion?: number;
}

export interface ImageElement {
  type: 'image';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
  size?: 'large' | 'medium' | 'small' | null;
}

export interface MessageSend {
  t: 'message.send';
  message: Step;
  fileReferences?: FileRef[];
  address?: null | ArtifactAddress;
}

export interface PdfElement {
  type: 'pdf';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
  page?: number | null;
}

export interface PlotlyElement {
  type: 'plotly';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
}

export interface Reload {
  t: 'reload';
}

export interface SessionClear {
  t: 'session.clear';
}

export interface SessionHandoff {
  t: 'session.handoff';
  chatProfile: string;
  nextThreadId?: string | null;
  keepTranscript?: boolean;
  hasTransitMessage?: boolean;
}

export interface SessionReady {
  t: 'session.ready';
  sessionId: string;
  threadId?: string | null;
  chatProfile?: string | null;
  restored?: boolean;
  heartbeatIntervalMs?: number;
}

export interface SidebarSlotRef {
  id: string;
  title?: string;
  elementIds?: string[];
  closable?: boolean;
  canvas?: boolean;
}

export interface SidebarState {
  t: 'sidebar.state';
  force?: boolean;
  slots?: SidebarSlotRef[];
  active?: string | null;
  visible?: boolean;
  rev?: number;
}

export interface SidebarUser {
  t: 'sidebar.user';
  op: 'activate' | 'close' | 'decline' | 'hide' | 'preview' | 'show' | 'topic';
  slot?: string | null;
  elementId?: string | null;
  topic?: string | null;
  rev?: number;
}

export interface Step {
  id: string;
  output?: string;
  name?: string;
  type?:
    | 'assistant_message'
    | 'embedding'
    | 'llm'
    | 'rerank'
    | 'retrieval'
    | 'run'
    | 'system_message'
    | 'tool'
    | 'undefined'
    | 'user_message';
  threadId?: string | null;
  parentId?: string | null;
  input?: string;
  createdAt?: string | null;
  start?: string | null;
  end?: string | null;
  isError?: boolean;
  streaming?: boolean;
  waitForAnswer?: boolean;
  showInput?: boolean | string;
  defaultOpen?: boolean;
  autoCollapse?: boolean;
  language?: string | null;
  icon?: string | null;
  command?: string | null;
  tags?: string[] | null;
  metadata?: Record<string, unknown> | null;
  generation?: Record<string, unknown> | null;
  feedback?: null | Feedback;
  wait?: null | Wait;
  steps?: Step[] | null;
  artifact?: string | null;
}

export interface StepDelete {
  t: 'step.delete';
  stepId: string;
}

export interface StepPatch {
  id: string;
  output?: string;
  name?: string;
  type?:
    | 'assistant_message'
    | 'embedding'
    | 'llm'
    | 'rerank'
    | 'retrieval'
    | 'run'
    | 'system_message'
    | 'tool'
    | 'undefined'
    | 'user_message';
  threadId?: string | null;
  parentId?: string | null;
  input?: string;
  createdAt?: string | null;
  start?: string | null;
  end?: string | null;
  isError?: boolean;
  streaming?: boolean;
  waitForAnswer?: boolean;
  showInput?: boolean | string;
  defaultOpen?: boolean;
  autoCollapse?: boolean;
  language?: string | null;
  icon?: string | null;
  command?: string | null;
  tags?: string[] | null;
  metadata?: Record<string, unknown> | null;
  generation?: Record<string, unknown> | null;
  feedback?: null | Feedback;
  wait?: null | Wait;
  artifact?: string | null;
}

export interface StepStreamStart {
  t: 'step.stream.start';
  step: Step;
}

export interface StepStreamToken {
  t: 'step.stream.token';
  id: string;
  token: string;
  isSequence?: boolean;
  isInput?: boolean;
}

export interface StepUpdate {
  t: 'step.update';
  step: StepPatch;
}

export interface StepUpsert {
  t: 'step.upsert';
  step: Step;
}

export interface Stop {
  t: 'stop';
}

export interface TaskIndicator {
  t: 'task.indicator';
  running: boolean;
  accepting?: boolean;
}

export interface TasklistElement {
  type: 'tasklist';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
}

export interface TextElement {
  type: 'text';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
  language?: string | null;
}

export interface Thread {
  id: string;
  createdAt?: string;
  name?: string | null;
  userId?: string | null;
  userIdentifier?: string | null;
  parentThreadId?: string | null;
  tags?: string[] | null;
  metadata?: Record<string, unknown> | null;
  steps?: Step[];
  elements?: (
    | ImageElement
    | TextElement
    | PdfElement
    | AudioElement
    | VideoElement
    | FileElement
    | PlotlyElement
    | DataframeElement
    | CustomElement
    | TasklistElement
  )[];
}

export interface ThreadFirstInteraction {
  t: 'thread.first_interaction';
  interaction: string;
  threadId: string;
  resume?: boolean;
}

export interface ThreadOpen {
  t: 'thread.open';
  threadId: string;
  keepTranscript?: boolean;
}

export interface ThreadParent {
  t: 'thread.parent';
  parentThreadId: string;
}

export interface ThreadRenamed {
  t: 'thread.renamed';
  threadId: string;
  name: string;
}

export interface ThreadResume {
  t: 'thread.resume';
  thread: Thread;
}

export interface Toast {
  t: 'toast';
  message: string;
  type?: 'error' | 'info' | 'success' | 'warning';
}

export interface VideoElement {
  type: 'video';
  id: string;
  name?: string;
  display?: 'inline' | 'page' | 'side';
  threadId?: string | null;
  forId?: string | null;
  url?: string | null;
  chainlitKey?: string | null;
  objectKey?: string | null;
  path?: string | null;
  mime?: string | null;
  size?: 'large' | 'medium' | 'small' | null;
  playerConfig?: Record<string, unknown> | null;
}

export interface Wait {
  texts?: string[];
  intervalMs?: number;
  loop?: boolean;
}

export type ServerMsg =
  | SessionReady
  | Error
  | Heartbeat
  | Reload
  | StepUpsert
  | StepUpdate
  | StepDelete
  | StepStreamStart
  | StepStreamToken
  | ElementUpsert
  | ElementRemove
  | ActionAdd
  | ActionRemove
  | AskStart
  | AskEnd
  | TaskIndicator
  | ThreadResume
  | ThreadFirstInteraction
  | ThreadParent
  | ThreadRenamed
  | ThreadOpen
  | SessionHandoff
  | SidebarState
  | ComposerState
  | ArtifactsState
  | Toast
  | AccountBadge;

export type ServerMsgTag =
  | 'session.ready'
  | 'error'
  | 'hb'
  | 'reload'
  | 'step.upsert'
  | 'step.update'
  | 'step.delete'
  | 'step.stream.start'
  | 'step.stream.token'
  | 'element.upsert'
  | 'element.remove'
  | 'action.add'
  | 'action.remove'
  | 'ask.start'
  | 'ask.end'
  | 'task.indicator'
  | 'thread.resume'
  | 'thread.first_interaction'
  | 'thread.parent'
  | 'thread.renamed'
  | 'thread.open'
  | 'session.handoff'
  | 'sidebar.state'
  | 'composer.state'
  | 'artifacts.state'
  | 'toast'
  | 'account.badge';

/** Exhaustive handler table: omitting a message is a compile error. */
export type ServerMsgHandlers = {
  [K in ServerMsg['t']]: (message: Extract<ServerMsg, { t: K }>) => void;
};

export type ClientMsg =
  | Hello
  | HeartbeatAck
  | SessionClear
  | Stop
  | MessageSend
  | AskReply
  | SidebarUser
  | ArtifactsUser;

export type ClientMsgTag =
  | 'hello'
  | 'hb.ack'
  | 'session.clear'
  | 'stop'
  | 'message.send'
  | 'ask.reply'
  | 'sidebar.user'
  | 'artifacts.user';

/** Exhaustive handler table: omitting a message is a compile error. */
export type ClientMsgHandlers = {
  [K in ClientMsg['t']]: (message: Extract<ClientMsg, { t: K }>) => void;
};
