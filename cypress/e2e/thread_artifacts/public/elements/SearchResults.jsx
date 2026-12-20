import { X } from 'lucide-react';

import { Button } from '@/components/ui/button';

// The content of an `art-{aid}` tab: a search, a shortlist or a supplier
// check. The feed card is the engine's; this is the long read behind it.
// Props are rebuilt by the app on every change and arrive in place (stable
// element id), so nothing here keeps state of its own.

function ResultCard({ card, rank }) {
  return (
    <div
      data-result-card={card.id}
      className="flex flex-col gap-1 rounded-lg border border-border p-2"
    >
      <div className="relative">
        <img
          src={card.image}
          alt={card.title}
          className="aspect-square w-full rounded-md object-cover"
        />
        {rank ? (
          <span className="absolute top-0 left-0 m-1 rounded-full bg-primary px-2 text-xs text-primary-foreground">
            {rank}
          </span>
        ) : null}
      </div>
      <div className="line-clamp-2 text-sm font-medium leading-snug">
        {card.title}
      </div>
      <div className="flex items-center justify-between text-sm">
        <span className="font-semibold tabular-nums">¥{card.price}</span>
        <span className="text-xs text-muted-foreground">MOQ {card.moq}</span>
      </div>
      <div className="truncate text-xs text-muted-foreground">
        {card.factory ? 'Фабрика · ' : ''}
        {card.seller} · {card.years} г.
      </div>
    </div>
  );
}

function Grid({ cards, ranked }) {
  return (
    <div className="grid grid-cols-2 gap-3">
      {cards.map((card, i) => (
        <ResultCard key={card.id} card={card} rank={ranked ? i + 1 : null} />
      ))}
    </div>
  );
}

function Header() {
  return (
    <div className="flex flex-col gap-0.5">
      <div className="text-xs text-muted-foreground">
        {props.topic} · {props.topicTitle} · {props.aid}
      </div>
      <div className="text-base font-semibold">{props.title}</div>
    </div>
  );
}

function Search() {
  const cards = props.cards || [];
  const chips = props.chips || [];
  return (
    <>
      <div className="text-sm text-muted-foreground">
        Показано {cards.length} из {props.total}
      </div>
      {chips.length ? (
        <div className="flex flex-wrap gap-2">
          {chips.map((chip) => (
            <span
              key={chip.key}
              data-filter-chip={chip.key}
              className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-xs"
            >
              {chip.label}
              <button
                type="button"
                aria-label="Снять фильтр"
                className="cursor-pointer"
                onClick={() =>
                  callAction({
                    name: 'refine_clear',
                    payload: { aid: props.aid }
                  })
                }
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
        </div>
      ) : null}
      <Grid cards={cards} />
      {props.canMore ? (
        <Button
          id="search-results-more"
          variant="outline"
          onClick={() =>
            callAction({ name: 'more', payload: { aid: props.aid } })
          }
        >
          Ещё 20
        </Button>
      ) : null}
    </>
  );
}

function Shortlist() {
  return (
    <>
      <div className="text-sm text-muted-foreground">
        {props.total} лучших из {props.root}: дешевле, фабрика, стаж
      </div>
      <Grid cards={props.cards || []} ranked />
      <Button
        onClick={() =>
          callAction({ name: 'supplier_check', payload: { aid: props.aid } })
        }
      >
        Проверить продавца лучшего
      </Button>
    </>
  );
}

function Supplier() {
  const s = props.supplier || {};
  const rows = [
    ['Продавец', s.seller],
    ['Тип', s.factory ? 'фабрика' : 'посредник'],
    ['Стаж', `${s.years} лет`],
    ['Рейтинг', s.rating],
    ['Возвраты', s.returns],
    ['Ответ', `в среднем ${s.response}`]
  ];
  return (
    <>
      <div className="flex flex-col divide-y rounded-lg border border-border">
        {rows.map(([label, value]) => (
          <div key={label} className="flex justify-between px-3 py-2 text-sm">
            <span className="text-muted-foreground">{label}</span>
            <span className="font-medium">{value}</span>
          </div>
        ))}
      </div>
      {(props.cards || []).length ? (
        <>
          <div className="text-sm text-muted-foreground">
            Его карточки в выдаче {props.root}
          </div>
          <Grid cards={props.cards} />
        </>
      ) : null}
    </>
  );
}

export default function SearchResults() {
  return (
    <div
      data-search-results={props.aid}
      data-mode={props.mode}
      className="flex flex-col gap-3 p-1"
    >
      <Header />
      {props.mode === 'shortlist' ? (
        <Shortlist />
      ) : props.mode === 'supplier' ? (
        <Supplier />
      ) : (
        <Search />
      )}
    </div>
  );
}
