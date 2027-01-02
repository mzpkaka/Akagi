import type { RefObject } from 'react'
import { Mahgen } from '@/components/Mahgen'
import { hexToRgba } from '@/lib/botShow'
import { mjaiToMahgen } from '@/lib/tileIdx'
import { cn } from '@/lib/utils'
import type { ShowItem } from '@/types'

// The bot's `meta.show` rows, rendered once and used twice: by the Bot Show
// dashboard tile and by the always-on-top overlay window. Purely presentational
// 閳?see `@/lib/botShow` for the helpers that turn a `bot-response` into rows.
//
// The two variants differ in which axis drives the tile size, and that is the
// whole reason they can't share one layout:
//
// - `tile` 閳?rows hug their content and the list scrolls inside a dashboard
//   tile that may be any height. Tile size follows the list's *width*.
// - `overlay` 閳?the window is small and its height is the scarce axis. Rows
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

function translateDiscardMode(text?: string) {
  return (text ?? '')
    .replace(/\btedashi\b/gi, '\u624b\u5207')
    .replace(/\btsumogiri\b/gi, '\u6a21\u5207')
}

function translateMiaiText(text?: string) {
  let value = text ?? ''
  value = value.replace(/\b(?:dahai|discard)\s*[:?]?\s*/i, '\u6253\u51fa ')
  value = value.replace(/\b(?:pon|chi|kan|daiminkan|ankan|kakan|ron|hora|tsumo|riichi|reach)\b/gi, (word) => ({
    pon: '\u78b0', chi: '\u5403', kan: '\u6760', daiminkan: '\u6760',
    ankan: '\u6760', kakan: '\u6760', ron: '\u8363\u548c',
    hora: '\u8363\u548c', tsumo: '\u81ea\u6478',
    riichi: '\u7acb\u76f4', reach: '\u7acb\u76f4',
  }[word.toLowerCase()] ?? word))
  const names: Record<string, string> = {
    E: '\u4e1c', S: '\u5357', W: '\u897f', N: '\u5317',
    P: '\u767d', F: '\u53d1', C: '\u4e2d',
    '1z': '\u4e1c', '2z': '\u5357', '3z': '\u897f',
    '4z': '\u5317', '5z': '\u767d', '6z': '\u53d1', '7z': '\u4e2d',
  }
  return value.replace(/(?<![A-Za-z0-9])(?:[0-9][mps]|[1-7]z|[ESWNPFC])(?![A-Za-z0-9])/gi, (tile) => {
    const upper = tile.toUpperCase()
    if (names[upper]) return names[upper]
    const lower = tile.toLowerCase()
    if (names[lower]) return names[lower]
    const suit = { m: '\u4e07', p: '\u7b52', s: '\u7d22' }[lower.slice(-1)]
    return lower[0] === '0' ? '\u7ea2' + '5' + suit : lower[0] + suit
  })
}

export function BotShowList({ items, containerRef, variant = 'tile', className }: Props) {
  const overlay = variant === 'overlay'
  const displayItems = items

  return (
    <ol
      ref={containerRef}
      className={cn('flex flex-col gap-1', overlay && 'min-h-full', className)}
    >
      {displayItems.map((it, i) => {
        let displayPais = it.pais
        if (it.type === 'chi' && it.pais?.length && it.consumed?.length) {
          const remaining = [...it.pais]
          for (const tile of it.consumed) {
            const index = remaining.indexOf(tile)
            if (index >= 0) remaining.splice(index, 1)
          }
          displayPais = [...it.consumed, ...remaining]
        }
        const seq = it.tiles || (displayPais ? mjaiToMahgen(displayPais) : '')
        return (
          <li
            key={i}
            className={cn(
              'flex gap-2 rounded-md border border-border px-2',
              // flex-1 + min-h-0: the row's height comes from the window, not
              // from the tile inside it 閳?which is what stops the tile's own
              // growth from feeding back into the measurement.
              overlay ? 'shrink-0 items-start py-2' : 'items-center overflow-hidden py-1.5',
            )}
            style={{
              backgroundColor: hexToRgba(it.color, 0.1),
              borderLeftColor: it.color,
              borderLeftWidth: it.color ? 3 : undefined,
            }}
          >
            {(it.models?.length ? it.models : it.model ? [it.model] : []).length > 0 && (
              <div className="flex shrink-0 items-center gap-1">
                {(it.models?.length ? it.models : it.model ? [it.model] : []).map((model) => (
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
                <span className={cn("font-semibold text-foreground", overlay ? "text-lg whitespace-pre-wrap break-words" : "text-base truncate")}>{translateDiscardMode(it.label)}</span>
              )}
              {it.note && (
                <span className={cn("text-xs text-muted-foreground", overlay ? "whitespace-pre-wrap break-words leading-snug" : "truncate")}>{(it.models?.includes('Miai') || it.model === 'Miai') ? translateMiaiText(it.note) : translateDiscardMode(it.note)}</span>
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
