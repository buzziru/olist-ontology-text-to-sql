import {useState} from 'react';

const LONGEST = 300;

export function Composer(props: {busy: boolean; placeholder: string; onSend: (question: string) => void}) {
  const [text, setText] = useState('');
  const ready = text.trim() !== '' && !props.busy;
  function send() {
    if (!ready) return;
    props.onSend(text.trim());
    setText('');
  }
  return (
    <form
      className="composer"
      onSubmit={event => {
        event.preventDefault();
        send();
      }}
    >
      <textarea
        rows={1}
        value={text}
        maxLength={LONGEST}
        placeholder={props.placeholder}
        aria-label="질문"
        onChange={event => setText(event.target.value)}
        onKeyDown={event => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            send();
          }
        }}
      />
      <button type="submit" disabled={!ready} aria-label="보내기">
        <svg viewBox="0 0 20 20" aria-hidden="true">
          <path d="M10 16V4M5 9l5-5 5 5" />
        </svg>
      </button>
    </form>
  );
}
