import { IFeedback } from './feedback';

type StepType =
  | 'assistant_message'
  | 'user_message'
  | 'system_message'
  | 'run'
  | 'tool'
  | 'llm'
  | 'embedding'
  | 'retrieval'
  | 'rerank'
  | 'undefined';

/**
 * Transient client-side "waiting" presentation for a message: shimmer plus a
 * rotation of status texts. Sent on `new_message`/`update_message` payloads
 * only — never persisted, so history renders the step statically.
 */
export interface IStepWait {
  /** Rotation texts; empty/absent means shimmer only over the output. */
  texts?: string[];
  /** Interval between text switches (default 5000, min 2000). */
  intervalMs?: number;
  /** Cycle through the texts instead of holding on the last one. */
  loop?: boolean;
}

export interface IStep {
  id: string;
  name: string;
  type: StepType;
  threadId?: string;
  parentId?: string;
  isError?: boolean;
  command?: string;
  showInput?: boolean | string;
  waitForAnswer?: boolean;
  input?: string;
  output: string;
  createdAt: number | string;
  start?: number | string;
  end?: number | string;
  feedback?: IFeedback;
  language?: string;
  defaultOpen?: boolean;
  autoCollapse?: boolean;
  streaming?: boolean;
  wait?: IStepWait;
  steps?: IStep[];
  metadata?: Record<string, any>;
  /**
   * The artifact whose feed card this step is. Its data is not here: the
   * card reads the node out of `artifactsState` by this id, so the step is
   * only the card's place in the feed, and its `output` the text to fall
   * back on where there is no live tree (a shared thread). Set by the
   * engine; a step the client sends never carries it.
   */
  artifact?: string;
  //legacy
  indent?: number;
}
