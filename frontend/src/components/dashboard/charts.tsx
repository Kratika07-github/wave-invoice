import { useId, useState, type ReactNode } from "react"
import { formatMoney } from "@/lib/format"

// Hand-rolled SVG charts — no chart library dependency. Each chart uses a
// fixed viewBox and scales to its container width.

const W = 640
const H = 300
const PAD = { top: 14, right: 12, bottom: 48, left: 72 }
const PLOT_W = W - PAD.left - PAD.right
const PLOT_H = H - PAD.top - PAD.bottom

export const CHART_COLORS = {
    solid: "#94a3b8", // slate-400
    solidHover: "#64748b", // slate-500
    hatchStroke: "#94a3b8",
    line: "#1e293b", // slate-800
    grid: "#e2e8f0", // slate-200
    axis: "#334155", // slate-700
    label: "#64748b", // slate-500
}

const compactFmt = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    notation: "compact",
    maximumFractionDigits: 1,
})

export function formatCompact(n: number): string {
    if (n === 0) return "₹0"
    return compactFmt.format(n)
}

/** Round axis ticks that always include 0 and cover [min, max]. */
export function niceTicks(minV: number, maxV: number, target = 4): number[] {
    let lo = Math.min(0, minV)
    let hi = Math.max(0, maxV)
    if (hi - lo === 0) hi = 1000
    const raw = (hi - lo) / target
    const mag = 10 ** Math.floor(Math.log10(raw))
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag
    lo = Math.floor(lo / step) * step
    hi = Math.ceil(hi / step) * step
    const ticks: number[] = []
    for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Math.round(v * 100) / 100)
    return ticks
}

function monthParts(iso: string): [string, string] {
    const d = new Date(iso + "T00:00:00")
    const m = d.toLocaleString("en-US", { month: "short" })
    return [m, `'${String(d.getFullYear()).slice(2)}`]
}

export function monthLabel(iso: string): string {
    const [m, y] = monthParts(iso)
    return `${m} ${y}`
}

function HatchPattern({ id }: { id: string }) {
    return (
        <pattern id={id} patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)">
            <rect width="6" height="6" fill="#ffffff" />
            <line x1="0" y1="0" x2="0" y2="6" stroke={CHART_COLORS.hatchStroke} strokeWidth="1.6" />
        </pattern>
    )
}

/** Swatch used in legends, matching the bar styles. */
export function LegendSwatch({ kind }: { kind: "solid" | "hatch" | "line" }) {
    const id = useId().replace(/:/g, "")
    if (kind === "line") {
        return (
            <svg width="20" height="12" aria-hidden>
                <line x1="1" y1="6" x2="19" y2="6" stroke={CHART_COLORS.line} strokeWidth="1.5" />
                <circle cx="10" cy="6" r="3.2" fill="#fff" stroke={CHART_COLORS.line} strokeWidth="1.5" />
            </svg>
        )
    }
    return (
        <svg width="18" height="12" aria-hidden>
            <defs>
                <HatchPattern id={id} />
            </defs>
            <rect
                x="0.5"
                y="0.5"
                width="17"
                height="11"
                rx="2.5"
                fill={kind === "solid" ? CHART_COLORS.solid : `url(#${id})`}
                stroke={CHART_COLORS.solid}
            />
        </svg>
    )
}

type Axis = { ticks: number[]; y: (v: number) => number }

function makeAxis(minV: number, maxV: number): Axis {
    const ticks = niceTicks(minV, maxV)
    const lo = ticks[0]
    const hi = ticks[ticks.length - 1]
    const y = (v: number) => PAD.top + PLOT_H - ((v - lo) / (hi - lo)) * PLOT_H
    return { ticks, y }
}

function Gridlines({ axis }: { axis: Axis }) {
    return (
        <g>
            {axis.ticks.map((t) => (
                <g key={t}>
                    <line
                        x1={PAD.left}
                        x2={W - PAD.right}
                        y1={axis.y(t)}
                        y2={axis.y(t)}
                        stroke={t === 0 ? CHART_COLORS.axis : CHART_COLORS.grid}
                        strokeWidth={t === 0 ? 1.2 : 1}
                    />
                    <text
                        x={PAD.left - 10}
                        y={axis.y(t)}
                        textAnchor="end"
                        dominantBaseline="middle"
                        fontSize="15"
                        fill={CHART_COLORS.label}
                    >
                        {formatCompact(t)}
                    </text>
                </g>
            ))}
        </g>
    )
}

function MonthLabels({ months, cx }: { months: string[]; cx: (i: number) => number }) {
    return (
        <g>
            {months.map((m, i) => {
                const [mon, yr] = monthParts(m)
                return (
                    <text key={m} x={cx(i)} y={H - PAD.bottom + 18} textAnchor="middle" fontSize="14" fill={CHART_COLORS.axis}>
                        <tspan x={cx(i)}>{mon}</tspan>
                        <tspan x={cx(i)} dy="16">
                            {yr}
                        </tspan>
                    </text>
                )
            })}
        </g>
    )
}

type TooltipRow = { label: string; value: number; swatch?: "solid" | "hatch" | "line" }

function ChartFrame({
    children,
    tooltip,
    ariaLabel,
}: {
    children: ReactNode
    tooltip: { xPct: number; title: string; rows: TooltipRow[] } | null
    ariaLabel: string
}) {
    return (
        <div className="relative">
            <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto select-none" role="img" aria-label={ariaLabel}>
                {children}
            </svg>
            {tooltip && (
                <div
                    className="pointer-events-none absolute top-0 z-10 min-w-40 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs shadow-md"
                    style={{
                        left: `${tooltip.xPct}%`,
                        transform: tooltip.xPct > 60 ? "translateX(calc(-100% - 12px))" : "translateX(12px)",
                    }}
                >
                    <div className="mb-1 font-medium text-slate-800">{tooltip.title}</div>
                    {tooltip.rows.map((r) => (
                        <div key={r.label} className="flex items-center justify-between gap-4 text-slate-600">
                            <span className="flex items-center gap-1.5">
                                {r.swatch && <LegendSwatch kind={r.swatch} />}
                                {r.label}
                            </span>
                            <span className="tabular-nums text-slate-900">{formatMoney(r.value)}</span>
                        </div>
                    ))}
                </div>
            )}
        </div>
    )
}

// ---------------------------------------------------------------------------
// Cash flow: inflow bars up, outflow (hatched) bars down, net change line
// ---------------------------------------------------------------------------

export type CashFlowPoint = { month: string; inflow: number; outflow: number; net: number }

export function CashFlowChart({ data }: { data: CashFlowPoint[] }) {
    const patternId = useId().replace(/:/g, "")
    const [hover, setHover] = useState<number | null>(null)
    const n = data.length || 1
    const slot = PLOT_W / n
    const barW = Math.min(22, slot * 0.45)
    const cx = (i: number) => PAD.left + slot * i + slot / 2

    const axis = makeAxis(
        Math.min(...data.map((d) => Math.min(-d.outflow, d.net)), 0),
        Math.max(...data.map((d) => Math.max(d.inflow, d.net)), 0)
    )
    const zero = axis.y(0)
    const linePath = data.map((d, i) => `${i === 0 ? "M" : "L"}${cx(i)},${axis.y(d.net)}`).join(" ")

    const h = hover !== null ? data[hover] : null
    return (
        <ChartFrame
            ariaLabel="Cash flow chart"
            tooltip={
                h
                    ? {
                          xPct: (cx(hover!) / W) * 100,
                          title: monthLabel(h.month),
                          rows: [
                              { label: "Inflow", value: h.inflow, swatch: "solid" },
                              { label: "Outflow", value: -h.outflow, swatch: "hatch" },
                              { label: "Net Change", value: h.net, swatch: "line" },
                          ],
                      }
                    : null
            }
        >
            <defs>
                <HatchPattern id={patternId} />
            </defs>
            <Gridlines axis={axis} />
            {data.map((d, i) => (
                <g key={d.month}>
                    {hover === i && (
                        <rect x={cx(i) - slot / 2} y={PAD.top} width={slot} height={PLOT_H} fill="#f1f5f9" />
                    )}
                    <rect
                        x={cx(i) - barW / 2}
                        y={axis.y(d.inflow)}
                        width={barW}
                        height={Math.max(0, zero - axis.y(d.inflow))}
                        rx="3"
                        fill={hover === i ? CHART_COLORS.solidHover : CHART_COLORS.solid}
                    />
                    <rect
                        x={cx(i) - barW / 2}
                        y={zero}
                        width={barW}
                        height={Math.max(0, axis.y(-d.outflow) - zero)}
                        rx="3"
                        fill={`url(#${patternId})`}
                        stroke={CHART_COLORS.solid}
                    />
                </g>
            ))}
            <Gridlines axis={{ ticks: [0], y: axis.y }} />
            <path d={linePath} fill="none" stroke={CHART_COLORS.line} strokeWidth="1.3" />
            {data.map((d, i) => (
                <circle key={d.month} cx={cx(i)} cy={axis.y(d.net)} r="3.5" fill="#fff" stroke={CHART_COLORS.line} strokeWidth="1.3" />
            ))}
            <MonthLabels months={data.map((d) => d.month)} cx={cx} />
            {data.map((d, i) => (
                <rect
                    key={d.month}
                    x={cx(i) - slot / 2}
                    y={PAD.top}
                    width={slot}
                    height={PLOT_H}
                    fill="transparent"
                    onMouseEnter={() => setHover(i)}
                    onMouseLeave={() => setHover(null)}
                />
            ))}
        </ChartFrame>
    )
}

// ---------------------------------------------------------------------------
// Profit and loss: grouped income (solid) + expenses (hatched) bars per month
// ---------------------------------------------------------------------------

export type IncomeExpensePoint = { month: string; income: number; expenses: number }

export function IncomeExpenseChart({ data }: { data: IncomeExpensePoint[] }) {
    const patternId = useId().replace(/:/g, "")
    const [hover, setHover] = useState<number | null>(null)
    const n = data.length || 1
    const slot = PLOT_W / n
    const barW = Math.min(14, slot * 0.28)
    const cx = (i: number) => PAD.left + slot * i + slot / 2

    const axis = makeAxis(0, Math.max(...data.map((d) => Math.max(d.income, d.expenses)), 0))
    const zero = axis.y(0)
    const h = hover !== null ? data[hover] : null

    return (
        <ChartFrame
            ariaLabel="Profit and loss chart"
            tooltip={
                h
                    ? {
                          xPct: (cx(hover!) / W) * 100,
                          title: monthLabel(h.month),
                          rows: [
                              { label: "Income", value: h.income, swatch: "solid" },
                              { label: "Expenses", value: h.expenses, swatch: "hatch" },
                              { label: "Net", value: h.income - h.expenses },
                          ],
                      }
                    : null
            }
        >
            <defs>
                <HatchPattern id={patternId} />
            </defs>
            <Gridlines axis={axis} />
            {data.map((d, i) => (
                <g key={d.month}>
                    {hover === i && (
                        <rect x={cx(i) - slot / 2} y={PAD.top} width={slot} height={PLOT_H} fill="#f1f5f9" />
                    )}
                    <rect
                        x={cx(i) - barW - 1}
                        y={axis.y(d.income)}
                        width={barW}
                        height={Math.max(0, zero - axis.y(d.income))}
                        rx="3"
                        fill={hover === i ? CHART_COLORS.solidHover : CHART_COLORS.solid}
                    />
                    <rect
                        x={cx(i) + 1}
                        y={axis.y(d.expenses)}
                        width={barW}
                        height={Math.max(0, zero - axis.y(d.expenses))}
                        rx="3"
                        fill={`url(#${patternId})`}
                        stroke={CHART_COLORS.solid}
                    />
                </g>
            ))}
            <Gridlines axis={{ ticks: [0], y: axis.y }} />
            <MonthLabels months={data.map((d) => d.month)} cx={cx} />
            {data.map((d, i) => (
                <rect
                    key={d.month}
                    x={cx(i) - slot / 2}
                    y={PAD.top}
                    width={slot}
                    height={PLOT_H}
                    fill="transparent"
                    onMouseEnter={() => setHover(i)}
                    onMouseLeave={() => setHover(null)}
                />
            ))}
        </ChartFrame>
    )
}

// ---------------------------------------------------------------------------
// Simple two-bar comparison (Net income: previous vs current)
// ---------------------------------------------------------------------------

export function ComparisonBarChart({ bars }: { bars: { label: string; value: number }[] }) {
    const axis = makeAxis(Math.min(...bars.map((b) => b.value), 0), Math.max(...bars.map((b) => b.value), 0))
    const zero = axis.y(0)
    const slot = PLOT_W / bars.length
    const barW = Math.min(150, slot * 0.32)
    const cx = (i: number) => PAD.left + slot * i + slot / 2
    const height = H - 20

    return (
        <svg viewBox={`0 0 ${W} ${height}`} className="w-full h-auto" role="img" aria-label="Net Income Comparison">
            <Gridlines axis={axis} />
            {bars.map((b, i) => {
                const top = Math.min(axis.y(b.value), zero)
                return (
                    <g key={b.label}>
                        <title>{`${b.label}: ${formatMoney(b.value)}`}</title>
                        <rect
                            x={cx(i) - barW / 2}
                            y={top}
                            width={barW}
                            height={Math.abs(zero - axis.y(b.value))}
                            rx="3"
                            fill={b.value < 0 ? "#fca5a5" : CHART_COLORS.solid}
                        />
                        <text x={cx(i)} y={H - PAD.bottom + 22} textAnchor="middle" fontSize="16" fill={CHART_COLORS.axis}>
                            {b.label}
                        </text>
                    </g>
                )
            })}
            <Gridlines axis={{ ticks: [0], y: axis.y }} />
        </svg>
    )
}

// ---------------------------------------------------------------------------
// Donut (Expenses breakdown)
// ---------------------------------------------------------------------------

export const DONUT_COLORS = ["#4b5563", "#6b7280", "#8b95a1", "#aab3be", "#cbd2da", "hatch"] as const

export type DonutSlice = { label: string; amount: number; percent: number }

function arcPath(cx: number, cy: number, rOuter: number, rInner: number, a0: number, a1: number): string {
    const p = (r: number, a: number) => [cx + r * Math.sin(a), cy - r * Math.cos(a)]
    const large = a1 - a0 > Math.PI ? 1 : 0
    const [x0, y0] = p(rOuter, a0)
    const [x1, y1] = p(rOuter, a1)
    const [x2, y2] = p(rInner, a1)
    const [x3, y3] = p(rInner, a0)
    return `M${x0},${y0} A${rOuter},${rOuter} 0 ${large} 1 ${x1},${y1} L${x2},${y2} A${rInner},${rInner} 0 ${large} 0 ${x3},${y3} Z`
}

export function sliceColor(i: number, label: string): string {
    if (label === "Other") return "hatch"
    return DONUT_COLORS[Math.min(i, DONUT_COLORS.length - 2)]
}

export function DonutChart({ slices }: { slices: DonutSlice[] }) {
    const patternId = useId().replace(/:/g, "")
    const [hover, setHover] = useState<number | null>(null)
    const size = 280
    const c = size / 2
    const rOuter = 128
    const rInner = 72
    const total = slices.reduce((s, x) => s + x.amount, 0) || 1

    let angle = 0
    const arcs = slices.map((s, i) => {
        const sweep = (s.amount / total) * Math.PI * 2
        // A single 100% slice can't be drawn as one arc — leave a hair gap.
        const a0 = angle
        const a1 = angle + Math.min(sweep, Math.PI * 2 - 0.0001)
        angle += sweep
        const mid = (a0 + a1) / 2
        const rLabel = (rOuter + rInner) / 2
        return { s, i, a0, a1, lx: c + rLabel * Math.sin(mid), ly: c - rLabel * Math.cos(mid) }
    })

    return (
        <svg viewBox={`0 0 ${size} ${size}`} className="w-full max-w-[280px] h-auto" role="img" aria-label="Expenses Breakdown">
            <defs>
                <HatchPattern id={patternId} />
            </defs>
            {arcs.map(({ s, i, a0, a1 }) => {
                const color = sliceColor(i, s.label)
                const grow = hover === i ? 4 : 0
                return (
                    <path
                        key={s.label}
                        d={arcPath(c, c, rOuter + grow, rInner, a0, a1)}
                        fill={color === "hatch" ? `url(#${patternId})` : color}
                        stroke="#fff"
                        strokeWidth="1.5"
                        onMouseEnter={() => setHover(i)}
                        onMouseLeave={() => setHover(null)}
                    >
                        <title>{`${s.label}: ${formatMoney(s.amount)} (${s.percent}%)`}</title>
                    </path>
                )
            })}
            {arcs.map(({ s, i, lx, ly }) =>
                s.percent >= 5 ? (
                    <text
                        key={s.label}
                        x={lx}
                        y={ly}
                        textAnchor="middle"
                        dominantBaseline="middle"
                        fontSize="13"
                        fontWeight="600"
                        pointerEvents="none"
                        fill={i <= 2 && s.label !== "Other" ? "#ffffff" : "#1e293b"}
                    >
                        {s.percent}%
                    </text>
                ) : null
            )}
        </svg>
    )
}

export function DonutLegendSwatch({ index, label }: { index: number; label: string }) {
    const color = sliceColor(index, label)
    if (color === "hatch") return <LegendSwatch kind="hatch" />
    return (
        <svg width="18" height="12" aria-hidden>
            <rect x="0.5" y="0.5" width="17" height="11" rx="2.5" fill={color} />
        </svg>
    )
}
