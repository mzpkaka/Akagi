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
        {items.length === 0 ? (
          <span className="text-muted-foreground text-sm px-1">{t('tile.bot_show_empty')}</span>
        ) : (
          <BotShowList items={items} containerRef={rowRef} />
        )}

        {show?.algorithm && (
          <section className="flex flex-col gap-1 border-t border-border pt-2">
            <span className="px-1 text-xs font-semibold text-foreground">算法推荐</span>
            <BotShowList items={[show.algorithm]} containerRef={rowRef} />
          </section>
        )}

                {show?.low_algorithm && (
          <section className="flex flex-col gap-1 border-t border-border pt-2">
            <span className="px-1 text-xs font-semibold text-foreground">{"\u4f4e\u4e00\u81f4\u7387\u63a8\u8350"}</span>
            <BotShowList items={[show.low_algorithm]} containerRef={rowRef} />
          </section>
        )}

        {show?.low_consistency && (
          <section className="flex flex-col gap-1 border-t border-border pt-2">
            <span className="px-1 text-xs font-semibold text-foreground">{"\u4f4e\u4e00\u81f4\u7387\u7edf\u8ba1"}</span>
            <div className="flex flex-wrap gap-1.5 px-1 text-xs">
              <div className="rounded-md bg-muted/60 px-2 py-1">
                <span className="text-muted-foreground">{"\u603b\u4f53\u4e00\u81f4\u7387 "}</span>
                <span className="font-mono font-semibold tabular-nums text-foreground">{show.low_consistency.overall}</span>
                <span className="text-muted-foreground">{" / \u76ee\u6807 "}{show.low_consistency.target}</span>
              </div>
              <div className="rounded-md bg-muted/60 px-2 py-1">
                <span className="text-muted-foreground">{"\u5747\u8861\u5dee\u8ddd "}</span>
                <span className="font-mono font-semibold tabular-nums text-foreground">{show.low_consistency.spread}</span>
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5 px-1">
              {show.low_consistency.models.map((stat) => (
                <div key={stat.model} className="flex items-center gap-1 rounded-md bg-muted/60 px-2 py-1 text-xs">
                  <span className="font-medium text-foreground">{stat.model}</span>
                  <span className="font-mono tabular-nums text-muted-foreground">{stat.value}</span>
                </div>
              ))}
            </div>
          </section>
        )}

{show?.consistency && show.consistency.length > 0 && (
          <section className="flex flex-col gap-1 border-t border-border pt-2">
            <span className="px-1 text-xs font-semibold text-foreground">当前半庄一致率</span>
            <div className="flex flex-wrap gap-1.5 px-1">
              {show.consistency.map((stat) => (
                <div key={stat.model} className="flex items-center gap-1 rounded-md bg-muted/60 px-2 py-1 text-xs">
                  <span className="font-medium text-foreground">{stat.model}</span>
                  <span className="font-mono tabular-nums text-muted-foreground">{stat.value}</span>
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    </TileFrame>
  )
}
