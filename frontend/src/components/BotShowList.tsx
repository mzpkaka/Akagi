import type { RefObject } from 'react'
import { Mahgen } from '@/components/Mahgen'
import { hexToRgba } from '@/lib/botShow'
import { mjaiToMahgen } from '@/lib/tileIdx'
import { cn } from '@/lib/utils'
import type { ShowItem } from '@/types'

// The bot's `meta.show` rows, rendered once and used twice: by the Bot Show
// dashboard tile and by the always-on-top overlay window. Purely presentational
// — see `@/lib/botShow` for the helpers that turn a `bot-response` into rows.
//
// The two variants differ in which axis drives the tile size, and that is the
// whole reason they can't share one layout:
//
// - `tile` — rows hug their content and the list scrolls inside a dashboard
//   tile that may be any height. Tile size follows the list's *width*.
// - `overlay` — the window is small and its height is the scarce axis. Rows
//   split the available height between them and each tile fills its own row, so
//   the list always reaches the bottom edge and the tiles grow when the user
//   drags the window taller. (Width-driven sizing here left a dead band under
//   the last row and tiles too small to read at a glance.)

const MODEL_DOT_COLORS: Record<string, string> = {
  Mortal: '#3b82f6',
  Prism: '#22c55e',
  Miai: '#f97316',
  PxR: '#a855f7',
}

type Props = {
  items: ShowItem[]
  /** `tile` variant only: the list element whose width drives tile sizing. */
  containerRef?: RefObject<HTMLOListElement | null>
  variant?: 'tile' | 'overlay'
  className?: string
}

export function BotShowList({ items, containerRef, variant = 'tile', className }: Props) {
  const overlay = variant === 'overlay'

  return (
    <ol
      ref={containerRef}
      className={cn('flex flex-col gap-1', overlay && 'min-h-full', className)}
    >
      {items.map((it, i) => {
        const seq = it.tiles ?? (it.pais ? mjaiToMahgen(it.pais) : '')
        return (
          <li
            key={i}
            className={cn(
              'flex gap-2 rounded-md border border-border px-2',
              // flex-1 + min-h-0: the row's height comes from the window, not
              // from the tile inside it — which is what stops the tile's own
              // growth from feeding back into the measurement.
              overlay ? 'shrink-0 items-start py-2' : 'items-center overflow-hidden py-1.5',
            )}
            style={{
              backgroundColor: hexToRgba(it.color, 0.1),
              borderLeftColor: it.color,
              borderLeftWidth: it.color ? 3 : undefined,
            }}
          >
            {it.models && it.models.length > 0 && (
              <div className="flex shrink-0 items-center gap-1">
                {it.models.map((model) => (
                  <span
                    key={model}
                    title={model}
                    aria-label={model}
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-bold text-white"
                    style={{ backgroundColor: MODEL_DOT_COLORS[model] ?? '#9ca3af' }}
                  >
                    {model === 'Mortal' ? 'M' : model === 'Prism' ? 'P' : model === 'Miai' ? 'A' : model === 'PxR' ? 'X' : model.slice(0, 1).toUpperCase()}
                  </span>
                ))}
              </div>
            )}
            {seq && (
              <Mahgen
                seq={seq}
                kind={overlay ? 'overlay-show' : 'bot-show'}
                // Overlay tiles measure their own row, so they must NOT be
                // handed the list element: Mahgen falls back to the parent <li>.
                containerRef={overlay ? undefined : containerRef}
              />
            )}
            <div className="flex min-w-0 flex-1 flex-col">
              {it.label && (
                <span className={cn("font-semibold text-foreground", overlay ? "text-lg whitespace-pre-wrap break-words" : "text-base truncate")}>{it.label}</span>
              )}
              {it.note && (
                <span className={cn("text-xs text-muted-foreground", overlay ? "whitespace-pre-wrap break-words leading-snug" : "truncate")}>{it.note}</span>
              )}
            </div>
            {it.value && (
              <span
                className={cn(
                  'font-mono tabular-nums text-foreground/90',
                  overlay ? 'text-base font-semibold' : 'text-sm font-semibold',
                )}
              >
                {it.value}
              </span>
            )}
          </li>
        )
      })}
    </ol>
  )
}
