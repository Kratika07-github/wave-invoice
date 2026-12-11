import { useId } from "react"
import face from "@/assets/assistant/assistant-face.webp"
import faceBlink from "@/assets/assistant/assistant-face-blink.webp"
import hiBlink from "@/assets/assistant/assistant-hi-blink.webp"
import hiBody from "@/assets/assistant/assistant-hi-body.webp"
import hiFront from "@/assets/assistant/assistant-hi-front.webp"
import hiHand from "@/assets/assistant/assistant-hi-hand.webp"
import standBlink from "@/assets/assistant/assistant-stand-blink.webp"
import standBody from "@/assets/assistant/assistant-stand-body.webp"
import standFront from "@/assets/assistant/assistant-stand-front.webp"
import standHand from "@/assets/assistant/assistant-stand-hand.webp"
import { cn } from "@/lib/utils"

/**
 * The same agent without a frame (background cut out), for the greeting after
 * sign-in: he leans in from the side of the screen, waves and blinks. Layers:
 * body, closed-eyes copy (blink), raised arm (swings from the elbow), shirt cuff;
 * the bottom edge fades out (asst-stand-fade) so the picture has no hard cut.
 */
export function AssistantStanding({ waving = false, className }: { waving?: boolean; className?: string }) {
    return (
        <span aria-hidden="true" className={cn("asst-stand-fade relative block", waving && "asst-stand-waving", className)}>
            <img src={standBody} alt="" draggable={false} className="absolute inset-0 size-full select-none" />
            <img src={standBlink} alt="" draggable={false} className="asst-photo-blink absolute inset-0 size-full select-none" />
            <img src={standHand} alt="" draggable={false} className="asst-stand-hand absolute inset-0 size-full select-none" />
            <img src={standFront} alt="" draggable={false} className="absolute inset-0 size-full select-none" />
        </span>
    )
}

/**
 * The assistant saying hi at the top of the chat: a 3D-style picture of a
 * support agent. His raised arm (hand + forearm) is a separate layer that
 * swings from the elbow (asst-hi-hand in index.css), so he really waves; the
 * shirt cuff is drawn over it so the joint stays hidden in the sleeve; a closed-eyes copy
 * shows for a moment now and then, so he blinks (asst-photo-blink).
 */
export function AssistantHi({ className }: { className?: string }) {
    return (
        <span aria-hidden="true" className={cn("relative block overflow-hidden rounded-full bg-white ring-1 ring-slate-900/5", className)}>
            <img src={hiBody} alt="" draggable={false} className="absolute inset-0 size-full select-none" />
            <img src={hiBlink} alt="" draggable={false} className="asst-photo-blink absolute inset-0 size-full select-none" />
            <img src={hiHand} alt="" draggable={false} className="asst-hi-hand absolute inset-0 size-full select-none" />
            <img src={hiFront} alt="" draggable={false} className="absolute inset-0 size-full select-none" />
        </span>
    )
}

/**
 * The assistant's face: an original illustrated help-desk person (grey blazer,
 * short hair, trimmed beard, headset, SmartInvoice badge). Drawn in SVG so it stays
 * sharp at every size and can move: it blinks, breathes, and (when `waving`)
 * waves hello. `mini` = just the head and shoulders for small round avatars.
 * Animations live in index.css (asst-*) and switch off for reduced motion.
 */
export function AssistantPerson({ waving = false, mini = false, className }: { waving?: boolean; mini?: boolean; className?: string }) {
    const bg = `asst-bg-${useId().replace(/:/g, "")}`
    return (
        <svg
            viewBox={mini ? "20 14 80 80" : "0 0 120 120"}
            aria-hidden="true"
            className={cn("block", waving && "asst-waving", className)}
        >
            <defs>
                <linearGradient id={bg} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor="#e2e8f0" />
                    <stop offset="1" stopColor="#f8fafc" />
                </linearGradient>
            </defs>
            <circle cx="60" cy="60" r="60" fill={`url(#${bg})`} />
            <g className="asst-breathe">
                {/* blazer, shirt, lapels */}
                <path d="M18 124 C20 98 36 88 60 87 C84 88 100 98 102 124 Z" fill="#475569" />
                <path d="M50 87 L60 106 L70 87 Z" fill="#dbeafe" />
                <path d="M50 87 L60 106 L54 110 L43 93 Z" fill="#334155" />
                <path d="M70 87 L60 106 L66 110 L77 93 Z" fill="#334155" />
                {/* neck, ears, head */}
                <path d="M53 72 h14 v14 q-7 5 -14 0 Z" fill="#b47f5a" />
                <circle cx="40.5" cy="60" r="4" fill="#d49b74" />
                <circle cx="79.5" cy="60" r="4" fill="#d49b74" />
                <ellipse cx="60" cy="58" rx="19" ry="21" fill="#d49b74" />
                {/* hair */}
                <path d="M41 54 Q40 35 60 34 Q80 35 79 54 Q77 44 70 41 Q60 43 51 41.5 Q44 45 41 54 Z" fill="#1f160f" />
                {/* face */}
                <path d="M49.5 52.5 q4 -2.2 7.5 -.3" stroke="#1f160f" strokeWidth="1.7" fill="none" strokeLinecap="round" />
                <path d="M63 52.2 q3.5 -1.9 7.5 .3" stroke="#1f160f" strokeWidth="1.7" fill="none" strokeLinecap="round" />
                <g className="asst-blink">
                    <ellipse cx="53.5" cy="58.8" rx="2.1" ry="2.5" fill="#1f2937" />
                    <ellipse cx="66.5" cy="58.8" rx="2.1" ry="2.5" fill="#1f2937" />
                    <circle cx="54.2" cy="58" r=".7" fill="#fff" />
                    <circle cx="67.2" cy="58" r=".7" fill="#fff" />
                </g>
                <path d="M60 61 q-1.6 4 1.2 4.6" stroke="#b47f5a" strokeWidth="1.4" fill="none" strokeLinecap="round" />
                <circle cx="48" cy="65.5" r="3" fill="#f59e9e" opacity=".35" />
                <circle cx="72" cy="65.5" r="3" fill="#f59e9e" opacity=".35" />
                {/* beard + smile */}
                <path
                    d="M42 64 Q44 79 60 80.5 Q76 79 78 64 Q76 72 70 73.5 Q66 71 60 71.5 Q54 71 50 73.5 Q44 72 42 64 Z"
                    fill="#1f160f"
                    opacity=".85"
                />
                <path d="M54.3 67.6 q5.7 4.6 11.4 0 q-5.7 2 -11.4 0 Z" fill="#fff" stroke="#7f2f2f" strokeWidth="1.2" />
                {/* headset */}
                <path d="M38.5 58 Q38.5 33 60 33 Q81.5 33 81.5 58" stroke="#1f2937" strokeWidth="2.6" fill="none" />
                <rect x="34.5" y="53" width="7.5" height="12.5" rx="3.6" fill="#1f2937" />
                <rect x="78" y="53" width="7.5" height="12.5" rx="3.6" fill="#1f2937" />
                <path d="M38 64.5 Q39.5 74.5 51 73.2" stroke="#1f2937" strokeWidth="1.8" fill="none" strokeLinecap="round" />
                <ellipse cx="52.4" cy="73" rx="2.8" ry="2" fill="#1f2937" />
                {/* SmartInvoice badge */}
                <rect x="71" y="100" width="11" height="13" rx="2" fill="#fff" />
                <rect x="71" y="100" width="11" height="4" rx="2" fill="#2563eb" />
                <rect x="73" y="106.5" width="7" height="1.6" rx=".8" fill="#cbd5e1" />
                <rect x="73" y="109.3" width="5" height="1.6" rx=".8" fill="#cbd5e1" />
            </g>
            {!mini && (
                <g className="asst-arm">
                    <path d="M87 97 L99.5 70" stroke="#475569" strokeWidth="11" strokeLinecap="round" />
                    <path d="M97.4 74.5 L102 64.5" stroke="#dbeafe" strokeWidth="10" opacity=".95" />
                    <ellipse cx="102.5" cy="58.5" rx="6.2" ry="7.6" fill="#d49b74" />
                    <ellipse cx="96.4" cy="61.5" rx="2.3" ry="3.8" transform="rotate(-30 96.4 61.5)" fill="#d49b74" />
                    <path d="M100 52.5 v4 M103 51.7 v4.5 M106 52.6 v4" stroke="#b47f5a" strokeWidth=".9" strokeLinecap="round" />
                </g>
            )}
        </svg>
    )
}

/** Small round face (same agent as the "Hi" picture) for the Ask SmartInvoice button, the
 *  chat header and next to answers. He blinks now and then. */
export function AssistantAvatar({ size = 28, className }: { size?: number; className?: string }) {
    return (
        <span
            aria-hidden="true"
            className={cn("relative block shrink-0 overflow-hidden rounded-full bg-white ring-1 ring-slate-900/5", className)}
            style={{ width: size, height: size }}
        >
            <img src={face} alt="" draggable={false} className="absolute inset-0 size-full select-none" />
            <img src={faceBlink} alt="" draggable={false} className="asst-photo-blink absolute inset-0 size-full select-none" />
        </span>
    )
}

/** "Ask SmartInvoice" button icon: a small friendly robot on a blue tile (blinks now and then). */
export function AssistantBot({ size = 36, className }: { size?: number; className?: string }) {
    const bg = `asst-bot-${useId().replace(/:/g, "")}`
    return (
        <svg viewBox="0 0 64 64" aria-hidden="true" className={cn("block shrink-0", className)} style={{ width: size, height: size }}>
            <defs>
                <linearGradient id={bg} x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0" stopColor="#1e3a8a" />
                    <stop offset="1" stopColor="#3b82f6" />
                </linearGradient>
            </defs>
            <rect width="64" height="64" rx="18" fill={`url(#${bg})`} />
            <line x1="32" y1="12" x2="32" y2="19" stroke="#fff" strokeWidth="2.5" strokeLinecap="round" />
            <circle cx="32" cy="10" r="3.2" fill="#fde68a" />
            <rect x="14" y="19" width="36" height="28" rx="11" fill="#fff" />
            <rect x="10" y="28" width="4" height="10" rx="2" fill="#fff" opacity=".85" />
            <rect x="50" y="28" width="4" height="10" rx="2" fill="#fff" opacity=".85" />
            <g className="asst-blink">
                <ellipse cx="25" cy="32" rx="3.6" ry="4.4" fill="#1e3a8a" />
                <ellipse cx="39" cy="32" rx="3.6" ry="4.4" fill="#1e3a8a" />
            </g>
            <path d="M26 40 q6 4.5 12 0" stroke="#1e3a8a" strokeWidth="2.6" fill="none" strokeLinecap="round" />
            <circle cx="20" cy="39" r="2.2" fill="#fca5a5" opacity=".8" />
            <circle cx="44" cy="39" r="2.2" fill="#fca5a5" opacity=".8" />
        </svg>
    )
}

/**
 * Full-body doll version of the same help-desk person, for the walk-in after
 * sign-in. `walking` swings the legs, `waving` waves the right hand.
 */
export function AssistantDoll({ walking = false, waving = false, className }: { walking?: boolean; waving?: boolean; className?: string }) {
    const k = useId().replace(/:/g, "")
    const id = (n: string) => `asst-d${n}-${k}`
    const u = (n: string) => `url(#${id(n)})`
    return (
        <svg
            viewBox="0 0 140 180"
            aria-hidden="true"
            className={cn("block overflow-visible", walking && "asst-walking", waving && "asst-dwaving", className)}
        >
            <defs>
                <radialGradient id={id("sk")} cx=".38" cy=".32" r=".75">
                    <stop offset="0" stopColor="#ecb894" />
                    <stop offset=".7" stopColor="#d49b74" />
                    <stop offset="1" stopColor="#b47f5a" />
                </radialGradient>
                <radialGradient id={id("ir")} cx=".5" cy=".35" r=".7">
                    <stop offset="0" stopColor="#5a3a24" />
                    <stop offset="1" stopColor="#140c07" />
                </radialGradient>
                <linearGradient id={id("hr")} x1="0" y1="0" x2=".6" y2="1">
                    <stop offset="0" stopColor="#3a2618" />
                    <stop offset="1" stopColor="#140d08" />
                </linearGradient>
                <linearGradient id={id("co")} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor="#64748b" />
                    <stop offset="1" stopColor="#475569" />
                </linearGradient>
                <linearGradient id={id("pa")} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor="#334155" />
                    <stop offset="1" stopColor="#1e293b" />
                </linearGradient>
            </defs>
            <ellipse cx="70" cy="173" rx="28" ry="4.5" fill="#0f172a" opacity=".14" />
            <g className="asst-legL">
                <rect x="55" y="126" width="14" height="36" rx="6" fill={u("pa")} />
                <ellipse cx="61" cy="164" rx="10" ry="5.5" fill="#1f2937" />
            </g>
            <g className="asst-legR">
                <rect x="71" y="126" width="14" height="36" rx="6" fill={u("pa")} />
                <ellipse cx="79" cy="164" rx="10" ry="5.5" fill="#1f2937" />
            </g>
            <g className="asst-dbody">
                <g className="asst-dbreathe">
                    {/* blazer, shirt, badge, left arm */}
                    <rect x="47" y="92" width="46" height="42" rx="15" fill={u("co")} />
                    <path d="M62 92 L70 108 L78 92 Z" fill="#dbeafe" />
                    <path d="M62 92 L70 108 L66 112 L56 97 Z M78 92 L70 108 L74 112 L84 97 Z" fill="#334155" />
                    <rect x="78" y="111" width="9" height="11" rx="2" fill="#fff" />
                    <rect x="78" y="111" width="9" height="3.5" rx="1.5" fill="#2563eb" />
                    <rect x="38" y="98" width="12" height="28" rx="6" fill={u("co")} transform="rotate(10 44 100)" />
                    <ellipse cx="41" cy="128" rx="5.5" ry="5" fill={u("sk")} />
                    {/* neck, ears, head, hair */}
                    <rect x="64" y="84" width="12" height="10" rx="4" fill="#b47f5a" />
                    <ellipse cx="38" cy="62" rx="5" ry="6" fill={u("sk")} />
                    <ellipse cx="102" cy="62" rx="5" ry="6" fill={u("sk")} />
                    <circle cx="70" cy="56" r="33" fill={u("sk")} />
                    <path d="M37 52 Q36 20 72 20 Q104 22 103 50 Q98 34 80 31 Q64 36 50 34 Q42 40 37 52 Z" fill={u("hr")} />
                    <path d="M58 27 q14 -5 28 0" stroke="#fff" strokeWidth="2" opacity=".18" fill="none" strokeLinecap="round" />
                    {/* face */}
                    <path d="M55 46 q5 -3 10 -1 M75 45 q5 -2 10 1" stroke="#140d08" strokeWidth="2.2" fill="none" strokeLinecap="round" />
                    <g className="asst-blink">
                        <ellipse cx="59" cy="60" rx="6.8" ry="8" fill={u("ir")} />
                        <ellipse cx="81" cy="60" rx="6.8" ry="8" fill={u("ir")} />
                        <circle cx="61.5" cy="56.5" r="2.4" fill="#fff" />
                        <circle cx="83.5" cy="56.5" r="2.4" fill="#fff" />
                    </g>
                    <path d="M45 66 Q47 86 70 88 Q93 86 95 66 Q92 76 84 78 Q78 74 70 74.5 Q62 74 56 78 Q48 76 45 66 Z" fill="#140d08" opacity=".88" />
                    <path d="M63 77 q7 5 14 0 q-7 2.4 -14 0 Z" fill="#fff" stroke="#7f2f2f" strokeWidth="1.2" />
                    <ellipse cx="50" cy="70" rx="4.5" ry="2.6" fill="#fb7185" opacity=".3" />
                    <ellipse cx="90" cy="70" rx="4.5" ry="2.6" fill="#fb7185" opacity=".3" />
                    {/* headset */}
                    <path d="M35 58 Q35 18 70 18 Q105 18 105 58" stroke="#1f2937" strokeWidth="3.5" fill="none" />
                    <rect x="29" y="50" width="11" height="17" rx="5" fill="#1f2937" />
                    <rect x="100" y="50" width="11" height="17" rx="5" fill="#1f2937" />
                    <path d="M34 64 Q36 78 52 80" stroke="#1f2937" strokeWidth="2.4" fill="none" strokeLinecap="round" />
                    <ellipse cx="54" cy="80" rx="3.4" ry="2.6" fill="#1f2937" />
                </g>
            </g>
            <g className="asst-darm">
                <rect x="86" y="72" width="12" height="32" rx="6" fill={u("co")} transform="rotate(38 92 100)" />
                <g transform="translate(113 72)">
                    <ellipse rx="7.5" ry="8.5" fill={u("sk")} />
                    <ellipse cx="-7.5" cy="3" rx="2.6" ry="4.2" transform="rotate(-35 -7.5 3)" fill={u("sk")} />
                    <path d="M-3 -8 v-3.5 M0 -8.5 v-4 M3 -8 v-3.5" stroke="#b47f5a" strokeWidth="2.6" strokeLinecap="round" />
                    <rect x="-6.5" y="6" width="13" height="4" rx="2" fill="#dbeafe" />
                </g>
            </g>
        </svg>
    )
}
