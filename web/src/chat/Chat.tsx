'use client';

import dynamic from 'next/dynamic';
import {useEffect, useRef, useState} from 'react';
import {EXAMPLES, type Example} from '@/examples/examples';
import {ask, Refused, wake} from './api';
import {Composer} from './Composer';
import {load, save, type Session, type Turn} from './sessions';
import {Guide} from '@/guide/Guide';
import {Sidebar} from './Sidebar';

const Answer = dynamic(() => import('./Answer').then(module => module.Answer), {ssr: false});

type Server = 'waking' | 'ready' | 'down';

const SLOW_AFTER = 10_000;

export function Chat() {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [server, setServer] = useState<Server>('waking');
  const [menuOpen, setMenuOpen] = useState(false);
  const [guiding, setGuiding] = useState(false);
  const [draft, setDraft] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const session = sessions.find(one => one.id === current);
  const count = session?.turns.length ?? 0;

  useEffect(() => {
    setSessions(load());
    wake().then(() => setServer('ready'), () => setServer('down'));
  }, []);

  useEffect(() => {
    if (count > 1) end.current?.scrollIntoView({behavior: 'smooth', block: 'start'});
  }, [count]);

  function change(id: string, next: (found: Session) => Session) {
    setSessions(before => {
      const after = before.map(one => (one.id === id ? next(one) : one));
      save(after);
      return after;
    });
  }

  function open(turn: Turn): string {
    const id = crypto.randomUUID();
    const made: Session = {
      id,
      title: turn.question,
      turns: [turn],
      dialog: turn.reply?.dialog ?? null,
      closed: false,
    };
    setSessions(before => {
      const after = [made, ...before];
      save(after);
      return after;
    });
    setCurrent(id);
    return id;
  }

  function go(id: string | null, question = '') {
    setCurrent(id);
    setDraft(question);
    setGuiding(false);
    setMenuOpen(false);
  }

  function show(example: Example) {
    const seen = sessions.find(one => one.title === example.question && one.turns.length === 1 && one.turns[0]?.reply);
    go(seen ? seen.id : open({question: example.question, reply: example.reply}));
  }

  /** `again`이면 답을 받지 못한 마지막 질문을 그 자리에서 다시 보낸다. */
  async function send(question: string, again = false) {
    if (asking || session?.closed) return;
    const dialog = session?.dialog ?? null;
    const id = session?.id ?? open({question});
    if (session) change(id, one => ({...one, turns: [...(again ? one.turns.slice(0, -1) : one.turns), {question}]}));
    setAsking(id);
    const finish = (part: Partial<Turn>, rest: Partial<Session> = {}) =>
      change(id, one => ({
        ...one,
        ...rest,
        turns: one.turns.map((turn, place) => (place === one.turns.length - 1 ? {...turn, ...part} : turn)),
      }));
    try {
      const reply = await ask(question, dialog);
      setServer('ready');
      finish({reply}, reply.kind === 'failed' ? {} : {dialog: reply.dialog ?? null, closed: !reply.dialog});
    } catch (error) {
      const refused = error instanceof Refused;
      const told = error instanceof Error ? error.message : String(error);
      finish({error: told, refused}, refused && error.endsDialog ? {closed: true} : {});
    } finally {
      setAsking(null);
    }
  }

  function openGuide() {
    go(null);
    setGuiding(true);
  }

  const composer = (
    <>
      <Composer
        key={current ?? `new ${draft}`}
        busy={asking !== null}
        placeholder={session ? '이어서 물어보세요' : '예: 2018년 주별 주문 수는?'}
        draft={session ? undefined : draft}
        onSend={send}
      />
      <p className="kept">질문은 답을 고치는 데 쓰려고 90일 동안 저장합니다. 개인정보는 적지 마세요.</p>
    </>
  );

  return (
    <div className="shell">
      <Sidebar
        sessions={sessions}
        current={current}
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        guiding={guiding}
        onNew={() => go(null)}
        onGuide={openGuide}
        onPick={go}
        onExample={show}
      />
      <main className="main" key={guiding ? 'guide' : 'chat'}>
        <button className="menu-button" onClick={() => setMenuOpen(true)} aria-label="메뉴 열기">
          <svg viewBox="0 0 20 20" aria-hidden="true">
            <path d="M3 6h14M3 10h14M3 14h14" />
          </svg>
        </button>
        {guiding ? (
          <Guide onQuestion={question => go(null, question)} />
        ) : !session ? (
          <section className="start">
            <h1>브라질 쇼핑몰 데이터에 물어보세요</h1>
            <p className="lead">2016년부터 2018년까지의 Olist 주문 약 10만 건을 한국어로 조회합니다.</p>
            {composer}
            <ServerState server={server} />
            <ul className="examples" aria-label="예시 질문">
              {EXAMPLES.map(example => (
                <li key={example.question}>
                  <button onClick={() => show(example)}>{example.question}</button>
                </li>
              ))}
            </ul>
            <button className="more-questions" onClick={openGuide}>
              물어볼 수 있는 것 모두 보기
            </button>
          </section>
        ) : (
          <>
            <div className="thread">
              {session.turns.map((turn, place) => {
                const last = place === session.turns.length - 1;
                return (
                  <article key={place} className="turn" ref={last ? end : undefined}>
                    <h2 className="question">{turn.question}</h2>
                    {turn.reply && (
                      <Answer screen={turn.reply.screen} onAsk={last && !session.closed ? send : undefined} />
                    )}
                    {turn.error && <p className="error">{turn.error}</p>}
                    {last && asking === session.id && (
                      <Waiting server={server} />
                    )}
                    {last && asking === null && !session.closed && canAskAgain(turn) && (
                      <button className="again" onClick={() => send(turn.question, true)}>
                        다시 묻기
                      </button>
                    )}
                  </article>
                );
              })}
            </div>
            <div className="dock">
              {session.closed ? (
                <p className="closed">
                  {session.turns.at(-1)?.refused
                    ? '이 대화는 더 이어갈 수 없습니다.'
                    : '한 대화에서는 질문 5개까지 이어 물을 수 있습니다.'}
                  <button onClick={() => go(null)}>새 대화</button>
                </p>
              ) : (
                composer
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}

/** 답이 오기 전에 창을 닫은 질문은 답도 오류도 없다. */
function canAskAgain(turn: Turn): boolean {
  if (turn.reply) return turn.reply.kind === 'failed';
  return !turn.refused;
}

function Waiting({server}: {server: Server}) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER);
    return () => clearTimeout(timer);
  }, []);
  const doing =
    server === 'waking'
      ? '서버를 켜고 있습니다. 처음에는 더 걸릴 수 있습니다'
      : slow
        ? '평소보다 오래 걸리고 있습니다. 조금 더 기다려 주세요'
        : '질문을 조회로 옮기고 있습니다';
  return (
    <p className="waiting" role="status">
      <span className="spinner" aria-hidden="true" />
      {doing}
    </p>
  );
}

function ServerState({server}: {server: Server}) {
  if (server === 'ready') return null;
  return (
    <p className="server" role="status">
      {server === 'waking'
        ? '서버를 켜고 있습니다. 그동안 아래 예시의 답은 바로 볼 수 있습니다.'
        : '서버에 연결하지 못했습니다. 아래 예시의 답은 볼 수 있습니다.'}
    </p>
  );
}
