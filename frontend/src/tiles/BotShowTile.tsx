import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { TileFrame } from '@/components/TileFrame'
import { BotShowList } from '@/components/BotShowList'
import { pickShow, visibleItems } from '@/lib/botShow'
import { useNotifyStore } from '@/stores/notifyStore'
import type { Breakpoint } from '@/tiles/defaults'

export function BotShowTile({ bp }: { bp: Breakpoint }) {
  const { t } = useTranslation()
  const responses = useNotifyStore((s) => s.responses)

  const show = useMemo(() => {
    for (let i = responses.length - 1; i >= 0; i--) {
      const s = pickShow(responses[i].meta)
      if (s) return s
    }
    return null
  }, [responses])

  const rowRef = useRef<HTMLOListElement>(null)
  // The dashboard tile has room for the bot's full candidate list; only the
  // overlay caps it.
  const items = visibleItems(show)

  return (
    <TileFrame
      id="bot-show"
      title={show?.title ?? t('tile.bot_show_default_title')}
      bp={bp}
      contentClassName="p-2"
    >
      <div className="flex flex-col gap-2">
        {show?.actual_consistency && show.actual_consistency.length > 0 && (
          <section className="flex flex-col gap-2 border-b border-border pb-3 mb-1">
            <span className="px-1 text-base font-bold text-foreground">实际动作一致率</span>
            <div className="grid grid-cols-2 gap-x-4 gap-y-2 px-1">
              {show.actual_consistency.map((item) => (
                <div key={item.model} className="flex items-center justify-between gap-2 text-sm">
                  <span className="font-semibold" style={{ color: ({ Mortal: '#3b82f6', Prism: '#22c55e', Miai: '#f97316', PxR: '#a855f7' } as Record<string, string>)[item.model] }}>{item.model}</span>
                  <span className="font-mono tabular-nums text-foreground">{item.value}</span>
                </div>
              ))}
            </div>
          </section>
        )}

{items.length > 0 && (
          <section className="flex flex-col gap-1">
            <span className="px-1 text-xs font-semibold text-foreground">模型 Top-1 推荐</span>
            <BotShowList items={items} containerRef={rowRef} />
          </section>
        )}

{show?.miai_top3 && show.miai_top3.length > 0 && (
          <section className="flex flex-col gap-1 border-t border-border pt-2">
            <span className="px-1 text-xs font-semibold text-foreground">辅助候选 Top-3 概率</span>
            <BotShowList items={show.miai_top3.slice(0, 3)} containerRef={rowRef} />
          </section>
        )}



        {show?.low_consistency && (
          <>
              {show.low_consistency.miai_balance_rank != null && (
                <span className="px-1 text-[11px] text-amber-500">
                  已启用 辅助候选 Top-{show.low_consistency.miai_balance_rank + 1} 平衡
                </span>
              )}
          <section className="flex flex-col gap-1 border-t border-border pt-2">
            <span className="px-1 text-xs font-semibold text-foreground">低一致率推荐</span>
            <BotShowList items={[{ ...show.low_consistency.item, models: show.low_consistency.models }]} containerRef={rowRef} />
            <span className="px-1 text-[11px] text-muted-foreground">Top-1 票数 {show.low_consistency.votes}/{show.low_consistency.vote_total} · {show.low_consistency.models.join(' / ')}</span>
          </section>
          </>
        )}

        {items.length === 0 && !show?.miai_top3?.length && !show?.actual_consistency?.length && !show?.low_consistency && (
          <span className="text-muted-foreground text-sm px-1">{t('tile.bot_show_empty')}</span>
        )}
      </div>
    </TileFrame>
  )
}
