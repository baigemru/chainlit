import { cn } from '@/lib/utils';

import { useArtifacts } from '@chainlit/react-client';

import AddressChip from './AddressChip';
import LimitBar from './LimitBar';

/**
 * The strip over the composer: the address chip, and under it the limit bar
 * when the thread has used its searches.
 *
 * In the flow, not floating: a strip laid over the feed would cover its last
 * message, and this one is there for the whole life of a thread with topics.
 * Hidden, with no padding, while the thread has none, so an application that
 * never calls `cl.Artifacts` keeps its composer exactly where it was. The
 * limit bar cannot appear without topics: a search is an artifact, and an
 * artifact lives in a topic.
 *
 * Hidden rather than unmounted: the chip has to be mounted before the first
 * topic arrives, or the frame that creates T1 and selects it would be the
 * pulse the chip takes as its baseline -- and the first topic would land
 * without the flash every later one gets.
 */
export default function ComposerArtifactsBar({
  className
}: {
  className?: string;
}) {
  const { state } = useArtifacts();
  return (
    <div
      id="composer-artifacts"
      className={cn(
        state.topics.length ? 'flex min-w-0 flex-col gap-1.5 pb-2' : 'hidden',
        className
      )}
    >
      <AddressChip />
      <LimitBar />
    </div>
  );
}
