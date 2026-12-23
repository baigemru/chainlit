import type { IStep } from '@chainlit/react-client';

// An artifact's card is a line of the turn (it stands inside the run) but not
// an answer: it is born "running" when the work starts, so counting it as one
// would put the turn's loader out before anything was said, and make it the
// message the turn's feedback hangs on -- a card draws no buttons of its own.
export const isAnswer = (s: IStep): boolean =>
  s.type === 'assistant_message' && !s.artifact;

// The answer the turn's copy and feedback hang on: one with words. A message
// that is only buttons (the app's next step, sent on its own under the reply)
// is not something to rate -- scoring it would put the thumbs beside the
// button and take them off the reply they judge.
export const isScoredAnswer = (s: IStep): boolean => isAnswer(s) && !!s.output;
