import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RotateCw, X } from 'lucide-react'
import { BotShowList } from '@/components/BotShowList'
import { pickShow, visibleItems } from '@/lib/botShow'
import { invoke, listen } from '@/lib/tauri'
import type { AppConfig, BotResponse, Notification, OverlayConfig, ShowMeta } from '@/types'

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
  const [modelRestart, setModelRestart] = useState<Record<string, string>>({})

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

    listen<Notification>('notify', (n) => {
      if (!n.id?.startsWith('ensemble-model-')) return
      const model = n.id.slice('ensemble-model-'.length)
      const status = n.title.includes('·') ? n.title.split('·').slice(1).join('·').trim() : n.title
      setModelRestart((current) => ({
        ...current,
        [model]: n.body ? `${status}：${n.body}` : status,
      }))
    }).then((u) => {
      if (cancelled) u()
      else unlistens.push(u)
    })

    listen<OverlayConfig>('overlay-config', (c) => setCfg(c)).then((u) => {
      if (cancelled) u()
      else unlistens.push(u)
    })

    return () => {
      cancelled = true
      unlistens.forEach((u) => u())
    }
  }, [])

  const items = visibleItems(show, cfg.top_n)

  const restartModel = async (model: string) => {
    setModelRestart((current) => ({ ...current, [model]: '\u91cd\u542f\u4e2d\u2026' }))
    try {
      await invoke<void>('restart_ensemble_model', { model })
      setModelRestart((current) => ({ ...current, [model]: '\u5df2\u8bf7\u6c42\uff0c\u7b49\u5f85\u6062\u590d\u72b6\u6001' }))
    } catch (error) {
      setModelRestart((current) => ({ ...current, [model]: `\u5931\u8d25\uff1a${String(error)}` }))
    }
  }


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
        className="flex h-full w-full flex-col overflow-hidden rounded-lg border border-border bg-background shadow-lg"
        style={{ opacity: cfg.opacity }}
      >
        <header
          className="flex shrink-0 items-center gap-1 px-2 pt-1.5 pb-1"
        >
          <div
            data-tauri-drag-region
            className="flex min-w-0 flex-1 cursor-grab items-center active:cursor-grabbing"
          >
            <span className="truncate text-[11px] font-medium text-muted-foreground">
              {show?.title ?? t('tile.bot_show_default_title')}
            </span>
          </div>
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
        <div className="min-h-0 flex-1 overflow-y-auto px-1.5 pb-1.5" style={{ pointerEvents: 'auto' }}>
          <div className="flex flex-col gap-2">
            <section className="flex flex-col gap-1 border-b border-border pb-2">
              <span className="px-1 text-xs font-semibold text-foreground">{ '\u6a21\u578b\u8fdb\u7a0b\u7ba1\u7406' }</span>
              <div className="grid grid-cols-2 gap-2">
                {([
                  { name: 'Mortal', badge: 'M', color: '#3b82f6' },
                  { name: 'Prism', badge: 'P', color: '#22c55e' },
                  { name: 'Miai', badge: 'A', color: '#f97316' },
                  { name: 'PxR', badge: 'X', color: '#a855f7' },
                ] as const).map((model) => (
                  <div key={model.name} className="flex min-w-0 items-center gap-1.5 rounded border border-border px-2 py-1.5">
                    <span className="font-bold" style={{ color: model.color }}>{model.badge}</span>
                    <span className="min-w-0 flex-1 truncate text-xs text-foreground">{model.name}</span>
                    <button
                      type="button"
                      onClick={() => void restartModel(model.name)}
                      disabled={modelRestart[model.name] === '\u91cd\u542f\u4e2d\u2026'}
                      title={`\u91cd\u542f ${model.name}`}
                      aria-label={`\u91cd\u542f ${model.name}`}
                      className="shrink-0 cursor-pointer rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:cursor-wait disabled:opacity-50"
                    >
                      <RotateCw className="size-3.5" />
                    </button>
                  </div>
                ))}
              </div>
              {Object.entries(modelRestart).map(([model, status]) => (
                <span key={model} className="px-1 text-[10px] text-muted-foreground">
                  {model}: {status}
                </span>
              ))}
              <span className="px-1 text-[10px] text-muted-foreground">
                { '\u70b9\u51fb\u53f3\u4fa7\u6309\u94ae\u53ef\u5355\u72ec\u91cd\u542f\u6a21\u578b' }
              </span>
            </section>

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
                <BotShowList items={items} variant="overlay" />
              </section>
            )}

{show?.miai_top3 && show.miai_top3.length > 0 && (
              <section className="flex flex-col gap-1 border-t border-border pt-2">
                <span className="px-1 text-xs font-semibold text-foreground">辅助候选 Top-3 概率</span>
                <BotShowList items={show.miai_top3.slice(0, 3)} variant="overlay" />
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
                <BotShowList items={[{ ...show.low_consistency.item, models: show.low_consistency.models }]} variant="overlay" />
                <span className="px-1 text-[11px] text-muted-foreground">Top-1 票数 {show.low_consistency.votes}/{show.low_consistency.vote_total} · {show.low_consistency.models.join(' / ')}</span>
              </section>
              </>
            )}

            {items.length === 0 && !show?.miai_top3?.length && !show?.actual_consistency?.length && !show?.low_consistency && (
              <span className="px-1 text-xs text-muted-foreground">{t('overlay.empty')}</span>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

