import {formatNumber} from '@/a2ui-kit/format';

type Table = {id: string; name: string; at: number[]; rows: number; links: string[]};

const WIDTH = 150;
const HEIGHT = 52;
const COLUMNS = [0, 190, 380, 570];
const ROWS = [0, 84, 168];

type Point = {x: number; y: number};

function corner({at: [column = 0, row = 0]}: Table): Point {
  return {x: COLUMNS[column] ?? 0, y: ROWS[row] ?? 0};
}

/** 같은 열이면 위아래로, 아니면 옆면끼리 잇는다. */
function path(from: Table, to: Table): string {
  const [left, right] = [corner(from), corner(to)].sort((a, b) => a.x - b.x || a.y - b.y) as [Point, Point];
  if (left.x === right.x) return `M${left.x + WIDTH / 2} ${left.y + HEIGHT}V${right.y}`;
  const middle = (left.x + WIDTH + right.x) / 2;
  return `M${left.x + WIDTH} ${left.y + HEIGHT / 2}H${middle}V${right.y + HEIGHT / 2}H${right.x}`;
}

export function Tables({tables}: {tables: Table[]}) {
  return (
    <div className="diagram">
      <svg viewBox="-1 -1 722 222" role="img" aria-label="테이블 관계">
        {tables.flatMap(table =>
          tables
            .filter(other => table.links.includes(other.id))
            .map(other => <path key={table.id + other.id} d={path(table, other)} />),
        )}
        {tables.map(table => {
          const {x, y} = corner(table);
          return (
            <g key={table.id} transform={`translate(${x} ${y})`}>
              <rect width={WIDTH} height={HEIGHT} rx={8} />
              <text x={12} y={22} className="table-name">
                {table.name}
              </text>
              <text x={12} y={40}>{formatNumber(table.rows)}행</text>
            </g>
          );
        })}
      </svg>
      <p>선은 id로 이어지는 관계입니다. 우편번호 위치는 배송 거리를 계산할 때만 썼습니다.</p>
    </div>
  );
}
