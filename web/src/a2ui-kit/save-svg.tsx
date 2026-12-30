'use client';

import {Download} from 'lucide-react';
import {download} from './download';
import {Button} from './ui/button';

const SVG = 'http://www.w3.org/2000/svg';
const COPIED = [
  'fill', 'fill-opacity', 'stroke', 'stroke-opacity', 'stroke-width', 'stroke-dasharray', 'stroke-dashoffset',
  'stroke-linecap', 'stroke-linejoin', 'opacity', 'visibility', 'display', 'stop-color', 'stop-opacity',
  'font-family', 'font-size', 'font-weight', 'text-anchor', 'dominant-baseline',
];
/** 그림 둘레의 여백. */
const MARGIN = 16;
const COLOR = /(?:oklch|oklab|lab|lch|rgba?|hsla?|color)\([^()]*\)|#[0-9a-f]{3,8}\b/gi;

/** 그림 편집기 가운데는 `oklch` 같은 색을 읽지 못하는 것이 있어 `rgb`로 바꾼다. */
function plain(color: string): string {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const context = canvas.getContext('2d');
  if (!context) return color;
  context.fillStyle = color;
  context.fillRect(0, 0, 1, 1);
  const [r = 0, g = 0, b = 0, a = 255] = context.getImageData(0, 0, 1, 1).data;
  return a === 255 ? `rgb(${r},${g},${b})` : `rgba(${r},${g},${b},${(a / 255).toFixed(3)})`;
}

function make(name: string, attributes: Record<string, string | number>): SVGElement {
  const element = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
  return element;
}

/** 화면의 스타일 없이도 같게 보이는 사본. */
function copied(chart: SVGSVGElement): SVGSVGElement {
  const copy = chart.cloneNode(true) as SVGSVGElement;
  const twins = [...copy.querySelectorAll('*')];
  [...chart.querySelectorAll('*')].forEach((original, place) => {
    const style = getComputedStyle(original);
    const twin = twins[place];
    for (const name of COPIED) {
      twin?.setAttribute(name, style.getPropertyValue(name).replace(COLOR, plain));
    }
    twin?.removeAttribute('style');
    twin?.removeAttribute('class');
  });
  copy.removeAttribute('style');
  copy.removeAttribute('class');
  return copy;
}

/** 줄마다의 글자와 자리. 화면에서 줄이 바뀐 곳에서 나눈다. */
function linesOf(node: Text): {text: string; box: DOMRect}[] {
  const range = document.createRange();
  const lines: {text: string; box: DOMRect}[] = [];
  [...node.data].reduce((start, letter) => {
    range.setStart(node, start);
    range.setEnd(node, start + letter.length);
    const box = range.getBoundingClientRect();
    const last = lines.at(-1);
    if (last && Math.abs(last.box.top - box.top) < 2) last.text += letter;
    else if (box.width > 0) lines.push({text: letter, box});
    return start + letter.length;
  }, 0);
  return lines;
}

/** 그림 한 장(제목, 범례, 차트)을 화면에 놓인 자리대로 옮긴 SVG. */
export function svgOf(figure: HTMLElement): string {
  const frame = figure.getBoundingClientRect();
  const root = make('svg', {
    xmlns: SVG, width: frame.width + 2 * MARGIN, height: frame.height + 2 * MARGIN,
    viewBox: `${-MARGIN} ${-MARGIN} ${frame.width + 2 * MARGIN} ${frame.height + 2 * MARGIN}`,
  });
  root.append(make('rect', {
    x: -MARGIN, y: -MARGIN, width: frame.width + 2 * MARGIN, height: frame.height + 2 * MARGIN,
    fill: plain(getComputedStyle(figure).backgroundColor),
  }));
  const walk = (element: Element) => {
    const style = getComputedStyle(element);
    if (element.hasAttribute('data-unsaved') || style.display === 'none' || style.visibility === 'hidden') return;
    const box = element.getBoundingClientRect();
    const [x, y] = [box.left - frame.left, box.top - frame.top];
    if (element instanceof SVGSVGElement) {
      const copy = copied(element);
      for (const [key, value] of Object.entries({x, y, width: box.width, height: box.height})) {
        copy.setAttribute(key, String(value));
      }
      root.append(copy);
      return;
    }
    const round = {x, y, width: box.width, height: box.height, rx: Math.min(parseFloat(style.borderRadius) || 0, box.height / 2)};
    const stops = style.backgroundImage.startsWith('linear-gradient') ? (style.backgroundImage.match(COLOR) ?? []) : [];
    if (element !== figure && stops.length > 1) {
      const id = `saved-${root.childElementCount}`;
      const gradient = make('linearGradient', {id});
      stops.forEach((color, place) => {
        gradient.append(make('stop', {offset: place / (stops.length - 1), 'stop-color': plain(color)}));
      });
      root.append(gradient, make('rect', {...round, fill: `url(#${id})`}));
    } else if (element !== figure && !/^(transparent|rgba\(0, 0, 0, 0\))$/.test(style.backgroundColor)) {
      root.append(make('rect', {...round, fill: plain(style.backgroundColor)}));
    }
    for (const child of element.childNodes) {
      if (child instanceof Element) walk(child);
      if (!(child instanceof Text)) continue;
      for (const line of linesOf(child)) {
        const text = make('text', {
          x: line.box.left - frame.left,
          y: line.box.top - frame.top + line.box.height / 2,
          'dominant-baseline': 'central',
          fill: plain(style.color),
          'font-family': style.fontFamily,
          'font-size': style.fontSize,
          'font-weight': style.fontWeight,
          style: `font-variant-numeric: ${style.fontVariantNumeric}`,
        });
        text.textContent = line.text.trimEnd();
        root.append(text);
      }
    }
  };
  walk(figure);
  return new XMLSerializer().serializeToString(root);
}

/** 이 단추가 든 `figure`를 내려받는다. */
export function SaveSvg({name}: {name: string}) {
  return (
    <Button
      variant="ghost"
      size="icon-xs"
      data-unsaved
      aria-label="차트를 SVG로 저장"
      title="SVG로 저장"
      onClick={event => {
        const figure = event.currentTarget.closest('figure');
        if (figure) download(name, 'svg', svgOf(figure));
      }}
    >
      <Download />
    </Button>
  );
}
