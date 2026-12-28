#!/usr/bin/env node
// 대기 목록을 읽어 알림, 세션 맥락, 측정값을 낸다(formats 3-6·7-2·8절).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { projectRoot, queuePath, findingsDir, readQueue, parseArgs, normPath } from './lib.mjs';

const sinceRetro = (es) => es.slice(es.findLastIndex((e) => e.kind === 'retro') + 1).filter((e) => e.at);
// 3-6 회고 알림: 마지막 retro 뒤의 작업 PR(harness false)을 작업마다 한 번 센다.
const RETRO_EVERY = 5;
function retroDue(es) {
  const tasks = new Set(sinceRetro(es).filter((e) => e.kind === 'pr' && e.harness === false).map((e) => e.task));
  return tasks.size >= RETRO_EVERY ? tasks.size : 0;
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
    if (due) ctx += '\n\n## solo-harness 회고 시점\n\n마지막 회고 뒤 작업 PR이 ' + due + '개 쌓였다. 사용자에게 회고 시점임을 알리고, signals.mjs log 결과를 보인다. 회고를 마치면 node "' + scriptsDir + '/record.mjs" retro --ref "<회고를 남긴 곳>"으로 남긴다.';
  } catch { /* 대기 목록을 못 읽어도 경로 안내는 낸다 */ }
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'SessionStart', additionalContext: ctx } }));
} else if (cmd === 'log') {
  // 마지막 회고 뒤의 평가 라운드와 PR을 기록된 순서대로 낸다. 라운드가 어느 PR의 것인지는 기록에 없어 정하지 않는다.
  console.log('at\ttask\tevent\tmust\tshould');
  for (const e of sinceRetro(entries())) {
    const at = e.at.slice(0, 16);
    if (e.kind === 'round') console.log([at, e.task, 'r' + e.n, e.counts?.[0] ?? '?', e.counts?.[1] ?? '?'].join('\t'));
    else if (e.kind === 'pr') console.log([at, e.task, 'PR', '-', '-'].join('\t'));
  }
} else {
  process.stderr.write('사용법: signals.mjs session | log\n');
  process.exit(1);
}
