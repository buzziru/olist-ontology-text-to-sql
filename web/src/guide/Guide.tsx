import {useState} from 'react';
import {formatNumber} from '@/a2ui-kit/format';
import guide from './guide.json';
import {Tables} from './Tables';

type Item = {name: string; meaning: string; questions: string[]};

const FIRST = 4;

/** `scripts/save_guide.py`가 뽑아 둔 지표와 기준. 서버가 꺼져 있어도 보인다. */
export function Guide({onQuestion}: {onQuestion: (question: string) => void}) {
  const {size, cards, cannot, tables} = guide;
  return (
    <section className="guide">
      <h1>물어볼 수 있는 것</h1>
      <p className="size">
        {size.from}부터 {size.to}까지 구매한 배송 완료 주문
        {size.counts.map(count => (
          <span key={count.name}>
            {count.name} <b>{formatNumber(count.value)}</b>
          </span>
        ))}
      </p>
      <div className="topics">
        {cards.map(card => (
          <Topic key={card.title} {...card} onQuestion={onQuestion} />
        ))}
      </div>
      <h2 className="part">답하지 못하는 것</h2>
      <ul className="cannot">
        {cannot.map(line => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <details className="tables">
        <summary>데이터가 담긴 테이블 {tables.length}개와 관계</summary>
        <Tables tables={tables} />
      </details>
    </section>
  );
}

function Topic(props: {title: string; metrics: Item[]; dimensions: Item[]; onQuestion: (question: string) => void}) {
  const [picked, setPicked] = useState<Item | null>(props.metrics[0] ?? null);
  const pick = (item: Item) => setPicked(before => (before === item ? null : item));
  return (
    <article className="topic">
      <h2>{props.title}</h2>
      <Chips label="지표" items={props.metrics} picked={picked} onPick={pick} />
      <Chips label="나눠 볼 기준" items={props.dimensions} picked={picked} onPick={pick} />
      {picked && (
        <div className="picked" aria-live="polite">
          <p>{picked.meaning}</p>
          <ul>
            {picked.questions.map(question => (
              <li key={question}>
                <button onClick={() => props.onQuestion(question)}>{question}</button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </article>
  );
}

function Chips(props: {label: string; items: Item[]; picked: Item | null; onPick: (item: Item) => void}) {
  const [all, setAll] = useState(false);
  const hidden = props.items.length - FIRST;
  return (
    <>
      <h3>{props.label}</h3>
      <ul className="chips">
        {(all ? props.items : props.items.slice(0, FIRST)).map(item => (
          <li key={item.name}>
            <button aria-pressed={item === props.picked} onClick={() => props.onPick(item)}>
              {item.name}
            </button>
          </li>
        ))}
        {!all && hidden > 0 && (
          <li>
            <button className="rest" onClick={() => setAll(true)}>
              {hidden}개 더 보기
            </button>
          </li>
        )}
      </ul>
    </>
  );
}
