import {EXAMPLES, type Example} from '@/examples/examples';
import type {Session} from './sessions';

type Props = {
  sessions: Session[];
  current: string | null;
  open: boolean;
  guiding: boolean;
  onClose: () => void;
  onNew: () => void;
  onGuide: () => void;
  onPick: (id: string) => void;
  onExample: (example: Example) => void;
};

export function Sidebar({sessions, current, open, guiding, onClose, onNew, onGuide, onPick, onExample}: Props) {
  return (
    <>
      {open && <div className="scrim" onClick={onClose} />}
      <nav className={open ? 'sidebar open' : 'sidebar'} aria-label="메뉴">
        <p className="brand">Olist에 묻기</p>
        <button className="new" onClick={onNew}>
          <svg viewBox="0 0 20 20" aria-hidden="true">
            <path d="M10 4v12M4 10h12" />
          </svg>
          새 대화
        </button>
        <button className="to-guide" aria-current={guiding || undefined} onClick={onGuide}>
          <svg viewBox="0 0 20 20" aria-hidden="true">
            <path d="M4 4h5v5H4zM11 4h5v5h-5zM4 11h5v5H4zM11 11h5v5h-5z" />
          </svg>
          물어볼 수 있는 것
        </button>
        <div className="lists">
          {sessions.length > 0 && (
            <>
              <h2>최근 대화</h2>
              <ul>
                {sessions.map(session => (
                  <li key={session.id}>
                    <button aria-current={session.id === current || undefined} onClick={() => onPick(session.id)}>
                      {session.title}
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
          {current && (
            <>
              <h2>예시 질문</h2>
              <ul>
                {EXAMPLES.map(example => (
                  <li key={example.question}>
                    <button onClick={() => onExample(example)}>{example.question}</button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
        <a className="source-link" href="https://github.com/buzziru/olist-ontology-text-to-sql">
          GitHub에서 코드 보기
        </a>
      </nav>
    </>
  );
}
