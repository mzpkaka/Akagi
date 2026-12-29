import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { X } from 'lucide-react'
import { BotShowList } from '@/components/BotShowList'
import { pickShow, visibleItems } from '@/lib/botShow'
import { invoke, listen } from '@/lib/tauri'
import type { AppConfig, BotResponse, OverlayConfig, ShowMeta } from '@/types'

// The always-on-top overlay window's entire UI. Mounted by main.tsx instead of
// the router when the window label is `overlay` 鈥?no sidebar, no statusbar, no
// route tree, and deliberately no `useTauriBridge`: this window wants one event
// (`bot-response`), not the whole app's state.
//
// The window itself is transparent; the rounded card below is the only thing
// that gets drawn. Everything inside the card is `pointer-events: none` so that
// a mousedown anywhere lands on the drag region and moves the window 鈥?except
// the close button, which opts back in.

// Only used if `get_config` fails 鈥?a blank overlay would be worse than a
// default-looking one. Mirrors `OverlayConfig::default()`.
const FALLBACK: OverlayConfig = {
  enabled: true,
  top_n: 3,
  opacity: 0.95,
  always_on_top: true,
}

export function Overlay() {
  const { t } = useTranslation()
  const [show, setShow] = useState<ShowMeta | null>(null)
  const [cfg, setCfg] = useState<OverlayConfig>(FALLBACK)

  useEffect(() => {
    const unlistens: Array<() => void> = []
    let cancelled = false
    let receivedLiveEvent = false

    // The window is opened by the backend, so config is already on disk;
    // `overlay-config` keeps us in step with later edits in Settings.
    invoke<AppConfig>('get_config')
      .then((c) => {
        if (!cancelled) setCfg(c.overlay)
      })
      .catch(() => {
        /* keep the fallback 鈥?a blank overlay would be worse than a default one */
      })

    

    const setupBotResponse = async () => {
      const unlisten = await listen<BotResponse>('bot-response', (r) => {
        receivedLiveEvent = true
        const s = pickShow(r.meta)
        if (s) setShow(s)
      })

      if (cancelled) {
        unlisten()
        return
      }

      unlistens.push(unlisten)

      try {
        const latest = await invoke<BotResponse | null>('get_latest_bot_response')
        if (!cancelled && !receivedLiveEvent && latest) {
          const s = pickShow(latest.meta)
          if (s) setShow(s)
        }
      } catch {
        // Keep listening even if the snapshot is unavailable.
      }
    }

    void setupBotResponse().catch(() => {})

    listen<OverlayConfig>('overlay-config', (c) => setCfg(c)).then((u) => unlistens.push(u))

    return () => {
      cancelled = true
      unlistens.forEach((u) => u())
    }
  }, [])

  const items = visibleItems(show, cfg.top_n)

  // Closing the overlay persists `enabled = false`, so it stays closed across
  // restarts. Settings is the way back.
  const close = () => {
    void invoke('set_overlay_enabled', { enabled: false }).catch(() => {})
  }

  return (
    <div
      data-tauri-drag-region
      className="h-screen w-screen overflow-hidden p-1 select-none cursor-grab active:cursor-grabbing"
    >
      <div
        data-tauri-drag-region
        className="flex h-full w-full flex-col overflow-hidden rounded-lg border border-border bg-background shadow-lg [&_*]:pointer-events-none"
        style={{ opacity: cfg.opacity }}
      >
        <header
          data-tauri-drag-region
          className="flex shrink-0 items-center gap-1 px-2 pt-1.5 pb-1"
        >
          <span className="flex-1 truncate text-[11px] font-medium text-muted-foreground">
            {show?.title ?? t('tile.bot_show_default_title')}
          </span>
          <button
            type="button"
            onClick={close}
            aria-label={t('overlay.close')}
            title={t('overlay.close')}
            className="shrink-0 cursor-pointer text-muted-foreground hover:text-foreground"
            style={{ pointerEvents: 'auto' }}
          >
            <X className="size-3.5" />
          </button>
        </header>

        {/* min-h-0 is what gives this a definite height to hand down: without it
            a flex child refuses to shrink below its content, the rows never get
            a height to split, and the list collapses to hugging its content. */}
        <div className="min-h-0 flex-1 overflow-y-auto px-1.5 pb-1.5">
          <div className="flex flex-col gap-2">
            {items.length === 0 ? (
              <span className="px-1 text-xs text-muted-foreground">{t('overlay.empty')}</span>
            ) : (
              <BotShowList items={items} variant="overlay" />
            )}

            {show?.algorithm && (
              <section className="flex flex-col gap-1 border-t border-border pt-2">
                <span className="px-1 text-xs font-semibold text-foreground">算法推荐</span>
                <BotShowList items={[show.algorithm]} variant="overlay" />
              </section>
            )}

                        {show?.low_algorithm && (
              <section className="flex flex-col gap-1 border-t border-border pt-2">
                <span className="px-1 text-xs font-semibold text-foreground">{"\u4f4e\u4e00\u81f4\u7387\u63a8\u8350"}</span>
                <BotShowList items={[show.low_algorithm]} variant="overlay" />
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
        </div>
      </div>
    </div>
  )
}

