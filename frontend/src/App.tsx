import { useEffect, useMemo, useState } from 'react'
import { api, ensureAuth, type Channel, type Me, type Raffle, type TrafficRow } from './api'
import { bootTelegram, haptic, startParam } from './telegram'
import Wheel from './Wheel'
import { buildSlices, settleRotation } from './slices'

type Tab = 'wheel' | 'prizes' | 'admin'

const pct = (v: number) => `${+(v * 100).toFixed(2)}%`

export default function App() {
  const [me, setMe] = useState<Me | null>(null)
  const [showAll, setShowAll] = useState(false)
  const [tab, setTab] = useState<Tab>('wheel')
  const [raffle, setRaffle] = useState<Raffle | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [rot, setRot] = useState(0)
  const [spinning, setSpinning] = useState(false)
  const [spunFor, setSpunFor] = useState<string | null>(null)
  const [traffic, setTraffic] = useState<TrafficRow[]>([])
  const [staff, setStaff] = useState<{ user_id: number; owner: boolean }[]>([])
  const [prizes, setPrizes] = useState<{ id: number; name: string; image: string; collection: string; number: number }[]>([])
  const [copied, setCopied] = useState(false)
  const [note, setNote] = useState('')
  const tgId = window.Telegram?.WebApp?.initDataUnsafe?.user?.id
  const admin = me?.admin === true || me?.owner === true || me?.id === 8585141542 || tgId === 8585141542

  const slices = useMemo(() => buildSlices(raffle?.players ?? []), [raffle])
  const ranked = useMemo(
    () => (raffle?.players ?? []).filter((p) => p.weight > 0).sort((a, b) => b.share - a.share),
    [raffle],
  )

  async function boot() {
    setErr('')
    bootTelegram()
    await ensureAuth()
    const profile = await api.me()
    setMe(profile)
    const rows = await api.raffles()
    const live = rows.items.find((r) => r.status === 'live' || r.status === 'spinning') ?? rows.items[0]
    if (live) setRaffle(await api.raffle(live.id))
  }

  useEffect(() => {
    boot().catch((e: Error) => setErr(e.message === 'Invalid initData' ? 'Откройте розыгрыш в Telegram' : e.message))
  }, [])

  useEffect(() => {
    if (!raffle) return
    const t = window.setInterval(() => {
      api.raffle(raffle.id).then(setRaffle).catch(() => undefined)
    }, 1800)
    return () => window.clearInterval(t)
  }, [raffle?.id])

  useEffect(() => {
    if (!raffle || (raffle.status !== 'spinning' && raffle.status !== 'done') || !raffle.winner) return
    const key = `${raffle.id}:${raffle.winner.id}:${raffle.spin_at}`
    if (spunFor === key) return
    const slice = slices.find((s) => s.id === raffle.winner?.id)
    if (!slice) return
    setSpunFor(key)
    setSpinning(true)
    setRot(settleRotation(slice.mid, 7))
    haptic()
    window.setTimeout(() => setSpinning(false), raffle.spin_ms)
  }, [raffle, slices, spunFor])

  async function run(fn: () => Promise<void>) {
    setBusy(true)
    setErr('')
    try {
      await fn()
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Ошибка')
    } finally {
      setBusy(false)
    }
  }

  async function refreshAdmin() {
    setStaff((await api.staff()).items)
    if (!raffle) return
    setTraffic((await api.traffic(raffle.id)).items)
  }

  const invite = raffle?.me.invite
    ? me?.bot_username
      ? `https://t.me/${me.bot_username}?start=${raffle.me.invite}`
      : `${location.origin}/?startapp=${raffle.me.invite}`
    : ''
  void startParam
  const visible = showAll ? ranked : ranked.slice(0, 8)
  const mine = ranked.find((p) => p.me)

  return (
    <div className="app">
      <header className="top">
        <div>
          <strong>Circle</strong>
          <span>{me?.name ?? '…'}</span>
        </div>
      </header>

      {tab === 'wheel' && !raffle && (
        <main className="panel">
          <h1>Круг</h1>
          <p className="muted">{err || 'Розыгрыш ещё не открыт.'}</p>
        </main>
      )}

      {tab === 'wheel' && raffle && (
        <main className="stage">
          <div className="wheel-col">
            <div className="wheel-wrap">
              <span className="pointer" aria-hidden>
                <svg viewBox="0 0 28 24">
                  <path d="M3 3 Q14 -1 25 3 L15.5 20 Q14 22.5 12.5 20 Z" fill="currentColor" />
                </svg>
              </span>
              <Wheel
                slices={slices}
                rotation={rot}
                spinning={spinning}
                spinMs={raffle.spin_ms}
                winnerId={raffle.status === 'done' || (!spinning && spunFor) ? raffle.winner?.id ?? null : null}
              />
              <div className="hub">
                <img src={raffle.nft.image} alt="" />
              </div>
            </div>
            <p className="nft-name">{raffle.nft.name}</p>
            <Countdown endsAt={raffle.ends_at} closed={raffle.closed} status={raffle.status} />
          </div>

          <div className="side">
          <p className="share">
            Твой шанс <b>{pct(raffle.me.share)}</b>
            <em>
              вес {raffle.me.weight} · {raffle.me.refs_counted} реф.
            </em>
          </p>

          {raffle.status === 'done' && raffle.winner && (
            <p className="win">Победитель {raffle.winner.name}. Подарок уже в призах.</p>
          )}

          <div className="actions">
            {!raffle.me.joined && raffle.status === 'live' && !raffle.closed && (
              <button type="button" disabled={busy} onClick={() => run(async () => setRaffle(await api.join(raffle.id)))}>
                Войти в круг
              </button>
            )}
            {raffle.me.joined && !raffle.me.subscribed && raffle.status === 'live' && !raffle.closed && (
              <>
                <p className="gate">Чтобы продолжить, подпишитесь на канал. Реферал засчитается после проверки.</p>
                {(raffle.channels ?? []).map((ch) =>
                  ch.url ? (
                    <a key={ch.url + ch.chat} className="ghost" href={ch.url} target="_blank" rel="noreferrer">
                      Подписаться: {ch.title}
                    </a>
                  ) : null,
                )}
                <button type="button" disabled={busy} onClick={() => run(async () => setRaffle(await api.checkSub(raffle.id)))}>
                  Проверить подписки
                </button>
              </>
            )}
            {raffle.me.subscribed && raffle.status === 'live' && !raffle.closed && (
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await navigator.clipboard.writeText(invite)
                    setCopied(true)
                    window.setTimeout(() => setCopied(false), 1600)
                  })
                }
              >
                {copied ? 'Ссылка скопирована' : 'Пригласить и расширить сектор'}
              </button>
            )}
          </div>
          </div>

          <section className="board-wrap">
            <div className="board-head">
              <h2>Участники</h2>
              <span>{ranked.length}</span>
            </div>
            {mine && (
              <div className="me-row">
                <i style={{ background: mine.color }} />
                <div>
                  <b>Ты</b>
                  <span>{mine.refs} реф.</span>
                </div>
                <strong>{pct(mine.share)}</strong>
              </div>
            )}
            <ol className="board">
              {visible.map((p, i) => (
                <li key={p.id} className={p.me ? 'is-me' : ''}>
                  <em>{i + 1}</em>
                  <i style={{ background: p.color }} />
                  <span>
                    {p.name}
                    <small>{p.refs} реф.</small>
                  </span>
                  <b>{pct(p.share)}</b>
                  <u style={{ width: `${Math.max(4, p.share * 100)}%`, background: p.color }} />
                </li>
              ))}
            </ol>
            {ranked.length > 8 && (
              <button type="button" className="more" onClick={() => setShowAll((v) => !v)}>
                {showAll ? 'Свернуть список' : `Показать всех · ${ranked.length}`}
              </button>
            )}
          </section>
        </main>
      )}

      {tab === 'prizes' && (
        <main className="panel">
          <h1>Призы</h1>
          {prizes.length === 0 && <p className="muted">Пока пусто. Подарок приходит сюда после спина.</p>}
          <div className="prizes">
            {prizes.map((p) => (
              <article key={p.id}>
                <img src={p.image} alt="" />
                <div>
                  <b>{p.name}</b>
                  <span>Подарок розыгрыша</span>
                </div>
              </article>
            ))}
          </div>
        </main>
      )}

      {tab === 'admin' && admin && !raffle && (
        <main className="panel">
          <h1>Админка</h1>
          <p className="muted">Розыгрышей пока нет — создайте первый.</p>
          {me?.owner && (
            <StaffForm
              busy={busy}
              staff={staff}
              onAdd={(id) =>
                run(async () => {
                  await api.addStaff(id)
                  setStaff((await api.staff()).items)
                })
              }
              onDrop={(id) =>
                run(async () => {
                  await api.dropStaff(id)
                  setStaff((await api.staff()).items)
                })
              }
            />
          )}
          <BroadcastForm
            busy={busy}
            onSend={(text) =>
              run(async () => {
                const res = await api.broadcast(text)
                setNote(`Рассылка: ушло ${res.sent}, не дошло ${res.failed}`)
              })
            }
          />
          <CreateForm
            busy={busy}
            onCreate={(body) =>
              run(async () => {
                const created = await api.create(body)
                const live = await api.live(created.id)
                setRaffle(live)
                setTab('admin')
                setNote('Новый розыгрыш открыт')
              })
            }
          />
          {note && <p className="note">{note}</p>}
        </main>
      )}

      {tab === 'admin' && admin && raffle && (
        <main className="panel">
          <h1>Админка</h1>
          <p className="muted">
            {raffle.title} · {raffle.status}
            {raffle.nft_url ? ' · ссылка подарка только здесь' : ''}
          </p>
          {raffle.nft_url && <p className="secret">{raffle.nft_url}</p>}
          <div className="winner-card">
            <span>Победитель</span>
            {raffle.winner ? (
              <>
                <b>{raffle.winner.name}</b>
                <em>id {raffle.winner.id}</em>
              </>
            ) : (
              <b>Появится после спина</b>
            )}
          </div>

          <div className="row">
            {raffle.status === 'draft' && (
              <button type="button" disabled={busy} onClick={() => run(async () => setRaffle(await api.live(raffle.id)))}>
                Открыть круг
              </button>
            )}
            {raffle.status === 'live' && (
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    setSpunFor(null)
                    setRot(0)
                    setRaffle(await api.spin(raffle.id))
                    setTab('wheel')
                  })
                }
              >
                Крутить колесо
              </button>
            )}
            <button type="button" className="ghost" disabled={busy} onClick={() => run(refreshAdmin)}>
              Обновить список
            </button>
          </div>

          <OddsForm
            busy={busy}
            onApply={(userId, mult) =>
              run(async () => {
                await api.odds(raffle.id, userId, mult)
                setRaffle(await api.raffle(raffle.id))
                await refreshAdmin()
                setNote(`Шанс для ${userId} обновлён`)
              })
            }
          />

          <EndsForm
            busy={busy}
            value={raffle.ends_at}
            onApply={(iso) =>
              run(async () => {
                setRaffle(await api.ends(raffle.id, iso))
                setNote('Срок розыгрыша обновлён')
              })
            }
          />

          <RefsForm
            busy={busy}
            onApply={(userId, refs) =>
              run(async () => {
                await api.refs(raffle.id, userId, refs)
                setRaffle(await api.raffle(raffle.id))
                await refreshAdmin()
                setNote(`Рефы для ${userId}: ${refs}`)
              })
            }
          />

          <BanForm
            busy={busy}
            onBan={(userId, banned) =>
              run(async () => {
                await api.ban(userId, banned)
                setRaffle(await api.raffle(raffle.id))
                await refreshAdmin()
                setNote(banned ? `Бан ${userId}` : `Разбан ${userId}`)
              })
            }
          />

          {me?.owner && (
            <StaffForm
              busy={busy}
              staff={staff}
              onAdd={(id) =>
                run(async () => {
                  await api.addStaff(id)
                  setStaff((await api.staff()).items)
                })
              }
              onDrop={(id) =>
                run(async () => {
                  await api.dropStaff(id)
                  setStaff((await api.staff()).items)
                })
              }
            />
          )}

          <BroadcastForm
            busy={busy}
            onSend={(text) =>
              run(async () => {
                const res = await api.broadcast(text)
                setNote(`Рассылка: ушло ${res.sent}, не дошло ${res.failed}`)
              })
            }
          />

          <CreateForm
            busy={busy}
            onCreate={(body) =>
              run(async () => {
                const created = await api.create(body)
                const live = await api.live(created.id)
                setRaffle(live)
                setNote('Новый розыгрыш открыт')
              })
            }
          />

          {note && <p className="note">{note}</p>}

          <div className="traffic">
            {traffic.map((row) => (
              <article key={row.user_id}>
                <div className="traffic-head">
                  <b>
                    {row.name} · {row.user_id}
                  </b>
                  <span>
                    шанс {pct(row.share)} · множитель {row.odds_mult}
                    {row.banned ? ' · бан' : ''}
                  </span>
                </div>
                <div className="mini">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await api.odds(raffle.id, row.user_id, Math.min(10000, +(row.odds_mult + 1).toFixed(2)))
                        setRaffle(await api.raffle(raffle.id))
                        await refreshAdmin()
                      })
                    }
                  >
                    +1 к шансу
                  </button>
                  <button
                    type="button"
                    className="ghost"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await api.ban(row.user_id, !row.banned)
                        await refreshAdmin()
                        setRaffle(await api.raffle(raffle.id))
                      })
                    }
                  >
                    {row.banned ? 'Разбан' : 'Бан'}
                  </button>
                </div>
              </article>
            ))}
          </div>
        </main>
      )}

      {err && <p className="err">{err}</p>}

      <nav className="nav">
        <button type="button" className={tab === 'wheel' ? 'is-on' : ''} onClick={() => setTab('wheel')}>
          Круг
        </button>
        <button
          type="button"
          className={tab === 'prizes' ? 'is-on' : ''}
          onClick={() => {
            setTab('prizes')
            api.prizes().then((r) => setPrizes(r.items)).catch((e: Error) => setErr(e.message))
          }}
        >
          Призы
        </button>
        {admin && (
          <button
            type="button"
            className={tab === 'admin' ? 'is-on' : ''}
            onClick={() => {
              setTab('admin')
              refreshAdmin().catch((e: Error) => setErr(e.message))
            }}
          >
            Админ
          </button>
        )}
      </nav>
    </div>
  )
}

function toLocalInput(iso: string | null) {
  if (!iso) return ''
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function EndsForm({ busy, value, onApply }: { busy: boolean; value: string | null; onApply: (iso: string | null) => void }) {
  const [endsAt, setEndsAt] = useState(toLocalInput(value))
  useEffect(() => setEndsAt(toLocalInput(value)), [value])
  return (
    <form
      className="create"
      onSubmit={(e) => {
        e.preventDefault()
        onApply(endsAt ? new Date(endsAt).toISOString() : null)
      }}
    >
      <h2>Срок розыгрыша</h2>
      <label>
        Дата окончания
        <input type="datetime-local" value={endsAt} onChange={(e) => setEndsAt(e.target.value)} />
      </label>
      <button type="submit" disabled={busy}>
        Сохранить срок
      </button>
    </form>
  )
}

function Countdown({ endsAt, closed, status }: { endsAt: string | null; closed: boolean; status: string }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [])
  if (!endsAt) return <p className="clock muted">Срок розыгрыша без ограничения</p>
  const left = new Date(endsAt).getTime() - now
  if (status === 'done') return <p className="clock">Розыгрыш завершён</p>
  if (closed || left <= 0) return <p className="clock is-end">Приём закрыт</p>
  const sec = Math.floor(left / 1000)
  const d = Math.floor(sec / 86400)
  const h = Math.floor((sec % 86400) / 3600)
  const m = Math.floor((sec % 3600) / 60)
  const s = sec % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  const until = new Date(endsAt).toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
  return (
    <p className="clock">
      До {until} · <b>{d > 0 ? `${d} дн. ` : ''}{pad(h)}:{pad(m)}:{pad(s)}</b>
    </p>
  )
}

function RefsForm({ busy, onApply }: { busy: boolean; onApply: (userId: number, refs: number) => void }) {
  const [id, setId] = useState('')
  const [refs, setRefs] = useState('10')
  return (
    <form
      className="create"
      onSubmit={(e) => {
        e.preventDefault()
        onApply(Number(id), Number(refs))
      }}
    >
      <h2>Рефы по id</h2>
      <p className="muted">Число добавляется к настоящим рефералам и увеличивает сектор.</p>
      <label>
        Telegram id
        <input value={id} onChange={(e) => setId(e.target.value)} inputMode="numeric" placeholder="8585…" />
      </label>
      <label>
        Кол-во рефов
        <input value={refs} onChange={(e) => setRefs(e.target.value)} inputMode="numeric" />
      </label>
      <button type="submit" disabled={busy || !id}>
        Поставить рефы
      </button>
    </form>
  )
}

function OddsForm({ busy, onApply }: { busy: boolean; onApply: (userId: number, mult: number) => void }) {
  const [id, setId] = useState('')
  const [mult, setMult] = useState('2')
  return (
    <form
      className="create"
      onSubmit={(e) => {
        e.preventDefault()
        onApply(Number(id), Number(mult))
      }}
    >
      <h2>Шанс по id</h2>
      <label>
        Telegram id
        <input value={id} onChange={(e) => setId(e.target.value)} inputMode="numeric" placeholder="8585…" />
      </label>
      <label>
        Множитель
        <input value={mult} onChange={(e) => setMult(e.target.value)} inputMode="decimal" />
      </label>
      <button type="submit" disabled={busy || !id}>
        Поставить шанс
      </button>
    </form>
  )
}

function BanForm({ busy, onBan }: { busy: boolean; onBan: (userId: number, banned: boolean) => void }) {
  const [id, setId] = useState('')
  return (
    <form className="create" onSubmit={(e) => e.preventDefault()}>
      <h2>Бан</h2>
      <label>
        Telegram id
        <input value={id} onChange={(e) => setId(e.target.value)} inputMode="numeric" />
      </label>
      <div className="mini">
        <button type="button" disabled={busy || !id} onClick={() => onBan(Number(id), true)}>
          Забанить
        </button>
        <button type="button" className="ghost" disabled={busy || !id} onClick={() => onBan(Number(id), false)}>
          Разбанить
        </button>
      </div>
    </form>
  )
}

function StaffForm({
  busy,
  staff,
  onAdd,
  onDrop,
}: {
  busy: boolean
  staff: { user_id: number; owner: boolean }[]
  onAdd: (id: number) => void
  onDrop: (id: number) => void
}) {
  const [id, setId] = useState('')
  return (
    <form
      className="create"
      onSubmit={(e) => {
        e.preventDefault()
        onAdd(Number(id))
        setId('')
      }}
    >
      <h2>Доступ в админку</h2>
      <p className="muted">Владелец 8585141542. Остальных добавляешь сам.</p>
      <label>
        Telegram id
        <input value={id} onChange={(e) => setId(e.target.value)} inputMode="numeric" />
      </label>
      <button type="submit" disabled={busy || !id}>
        Выдать админку
      </button>
      <ul className="staff">
        {staff.map((s) => (
          <li key={s.user_id}>
            <span>{s.user_id}</span>
            {s.owner ? <em>владелец</em> : (
              <button type="button" className="ghost" disabled={busy} onClick={() => onDrop(s.user_id)}>
                Снять
              </button>
            )}
          </li>
        ))}
      </ul>
    </form>
  )
}

function BroadcastForm({ busy, onSend }: { busy: boolean; onSend: (text: string) => void }) {
  const [text, setText] = useState('')
  return (
    <form
      className="create"
      onSubmit={(e) => {
        e.preventDefault()
        onSend(text)
      }}
    >
      <h2>Рассылка</h2>
      <label>
        Текст
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} placeholder="Сообщение всем, кто открывал Circle" />
      </label>
      <button type="submit" disabled={busy || !text.trim()}>
        Отправить рассылку
      </button>
    </form>
  )
}

function CreateForm({ busy, onCreate }: { busy: boolean; onCreate: (body: Record<string, unknown>) => void }) {
  const [title, setTitle] = useState('Новый круг')
  const [nftUrl, setNftUrl] = useState('')
  const [preview, setPreview] = useState<{ name: string; image: string } | null>(null)
  const [channels, setChannels] = useState<Channel[]>([{ chat: '', url: '', title: '' }])
  const [endsAt, setEndsAt] = useState('')
  const [hint, setHint] = useState('')

  return (
    <form
      className="create"
      onSubmit={(e) => {
        e.preventDefault()
        onCreate({
          title,
          nft_url: nftUrl,
          channels: channels.filter((c) => c.chat || c.url),
          ends_at: endsAt ? new Date(endsAt).toISOString() : null,
        })
      }}
    >
      <h2>Новый розыгрыш</h2>
      <label>
        Название
        <input value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label>
        Ссылка на NFT
        <input
          value={nftUrl}
          onChange={(e) => setNftUrl(e.target.value)}
          placeholder="https://t.me/nft/…"
        />
      </label>
      <button
        type="button"
        className="ghost"
        disabled={busy || !nftUrl}
        onClick={async () => {
          setHint('')
          try {
            const gift = await api.preview(nftUrl)
            setPreview(gift)
          } catch (e) {
            setPreview(null)
            setHint(e instanceof Error ? e.message : 'Нет картинки')
          }
        }}
      >
        Показать картинку
      </button>
      {preview && (
        <div className="preview">
          <img src={preview.image} alt="" />
          <span>{preview.name}</span>
        </div>
      )}
      {hint && <p className="muted">{hint}</p>}

      <label>
        Дата окончания
        <input type="datetime-local" value={endsAt} onChange={(e) => setEndsAt(e.target.value)} />
      </label>

      <h2>Каналы</h2>
      {channels.map((ch, i) => (
        <div key={i} className="chan">
          <input
            value={ch.chat}
            placeholder="@channel или id"
            onChange={(e) => setChannels((prev) => prev.map((row, n) => (n === i ? { ...row, chat: e.target.value } : row)))}
          />
          <input
            value={ch.url}
            placeholder="https://t.me/…"
            onChange={(e) => setChannels((prev) => prev.map((row, n) => (n === i ? { ...row, url: e.target.value } : row)))}
          />
        </div>
      ))}
      <button type="button" className="ghost" onClick={() => setChannels((prev) => [...prev, { chat: '', url: '', title: '' }])}>
        Добавить канал
      </button>
      <button type="submit" disabled={busy || !nftUrl}>
        Создать и открыть
      </button>
    </form>
  )
}
