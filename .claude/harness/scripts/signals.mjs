#!/usr/bin/env node
// 대기 목록을 읽어 알림, 세션 맥락, 측정값을 낸다(formats 3-6·7-2·8절).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { projectRoot, queuePath, findingsDir, readQueue, parseArgs, normPath } from './lib.mjs';

// 작업마다 앞 PR 뒤부터 이 PR까지의 라운드를 묶는다. 브랜치 이름을 다시 쓴 작업도 PR마다 나뉜다.
// 라운드 없이 다시 연 pr 줄은 앞 줄을 대신한다.
function prsOf(es) {
  const open = new Map();
  const last = new Map();
  const prs = [];
  for (const e of es) {
    if (!e.at) continue;
    if (e.kind === 'round') {
      if (!open.has(e.task)) open.set(e.task, new Map());
      open.get(e.task).set(e.n, e);
    } else if (e.kind === 'pr') {
      const rounds = open.get(e.task);
      if (!rounds && last.has(e.task)) { Object.assign(last.get(e.task), { at: e.at, harness: e.harness }); continue; }
      const pr = { task: e.task, at: e.at, harness: e.harness, rounds: [...(rounds?.values() ?? [])].sort((x, y) => x.n - y.n) };
      prs.push(pr);
      last.set(e.task, pr);
      open.delete(e.task);
    }
  }
  return prs;
}
// 3-6 회고 알림: 마지막 retro 뒤의 작업 PR(harness false)을 센다.
const RETRO_EVERY = 5;
function retroDue(es) {
  const since = es.findLast((e) => e.kind === 'retro')?.at ?? '';
  const n = prsOf(es).filter((p) => p.at > since && p.harness === false).length;
  return n >= RETRO_EVERY ? n : 0;
}

const a = parseArgs(process.argv.slice(2));
const cmd = a._[0];
const root = projectRoot();
// 세션 맥락에 내는 경로는 Git Bash에서도 그대로 쓰이게 /로 낸다.
const scriptsDir = normPath(path.dirname(fileURLToPath(import.meta.url)));
const entries = () => readQueue(queuePath(root));

if (cmd === 'session') {
  // 5절: 운영 원칙을 앞에 붙인다.
  const principles = fs.readFileSync(path.join(scriptsDir, '..', 'context', 'session.md'), 'utf8').trim() + '\n\n';
  let ctx = principles + 'solo-harness 스크립트 폴더: ' + scriptsDir + '. findings 폴더: ' + normPath(findingsDir(root)) + '.';
  try {
    const due = retroDue(entries());
    if (due) ctx += '\n\n## solo-harness 회고 시점\n\n마지막 회고 뒤 작업 PR이 ' + due + '개 쌓였다. 사용자에게 회고 시점임을 알리고, signals.mjs prs 결과를 보인다. 회고를 마치면 node "' + scriptsDir + '/record.mjs" retro --ref "<회고를 남긴 곳>"으로 남긴다.';
  } catch { /* 대기 목록을 못 읽어도 경로 안내는 낸다 */ }
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'SessionStart', additionalContext: ctx } }));
} else if (cmd === 'prs') {
  // 라운드마다의 must와 should 수. 기록이 없으면 -.
  const counts = (rounds, k) => rounds.map((r) => r.counts?.[k] ?? '?').join(',') || '-';
  console.log('date\ttask\tmust\tshould');
  for (const p of prsOf(entries())) console.log([p.at.slice(0, 10), p.task, counts(p.rounds, 0), counts(p.rounds, 1)].join('\t'));
} else {
  process.stderr.write('사용법: signals.mjs session | prs\n');
  process.exit(1);
}
