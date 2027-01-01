import { NavLink } from 'react-router-dom'
import { useSchemas, useSession } from '@/api/queries'
import { BESPOKE_TABS, CATEGORY_LABEL, CATEGORY_ORDER } from '@/lib/nav'
import { Skeleton } from '@/components/ui'
import { cx, labelText } from '@/lib/util'
import type { TabCategory } from '@/api/types'
import s from './shell.module.css'

interface Item {
  key: string
  label: string
  icon: string
  route: string
  category: TabCategory
  ready: boolean
  /** The licence feature that shows it, when not its own key. */
  feature?: string
}

/*
 * Grouped navigation, and a route per tab.
 *
 * Every tab has a URL you can bookmark or send to someone, and the grouping
 * says which of them make a picture from nothing and which of them change one
 * you already have.
 *
 * A tab absent from the licence is absent from here — but this render gate is
 * only the visible half, because a route registered unconditionally would be
 * reachable whatever the nav shows. The enforcement that counts is
 * server-side: see "The licence gate on the API" in
 * `docs/architecture/licensing-and-features.md`.
 */
export function Nav() {
  const { data: schemas, isLoading } = useSchemas()
  const { data: session } = useSession()

  if (isLoading || !schemas) {
    return (
      <nav className={s.nav}>
        {[0, 1, 2].map((group) => (
          <div key={group} className={s.navGroup}>
            <Skeleton width={68} height={11} style={{ margin: '0 12px 10px' }} />
            {[0, 1].map((row) => (
              <Skeleton key={row} height={32} radius="var(--r-md)" style={{ margin: '1px 0' }} />
            ))}
          </div>
        ))}
      </nav>
    )
  }

  const granted = session?.features
  const items: Item[] = [
    ...schemas.map((schema): Item => ({
      key: schema.key,
      label: labelText(schema.label),
      icon: schema.icon,
      route: schema.route,
      category: schema.category,
      // Every schema-driven tab is submittable; only a bespoke page can be
      // unfinished, and BESPOKE_TABS says which.
      ready: true,
    })),
    ...BESPOKE_TABS,
  ].filter(
    (item) =>
      (!granted || granted.includes(item.feature ?? item.key)) &&
      // Studio's projects are the owner's; the guest link does not serve it.
      !(session?.guest && item.key === 'studio'),
  )

  return (
    <nav className={s.nav}>
      {CATEGORY_ORDER.map((category) => {
        const group = items.filter((item) => item.category === category)
        if (group.length === 0) return null
        return (
          <div key={category} className={s.navGroup}>
            <div className={s.navTitle}>{CATEGORY_LABEL[category]}</div>
            {group.map((item) => (
              <NavLink
                key={item.key}
                to={item.route}
                className={({ isActive }) => cx(s.navLink, isActive && s.navActive)}
              >
                <span className={s.navIcon} aria-hidden>
                  {item.icon}
                </span>
                <span className={s.navLabel}>{item.label}</span>
                {!item.ready && <span className={s.navBadge}>soon</span>}
              </NavLink>
            ))}
          </div>
        )
      })}

      {!session?.guest && (
        <div className={s.navFoot}>
          <NavLink
            to="/pricing"
            className={({ isActive }) => cx(s.navLink, isActive && s.navActive)}
          >
            <span className={s.navIcon} aria-hidden>
              ✦
            </span>
            <span className={s.navLabel}>Plans &amp; features</span>
          </NavLink>
        </div>
      )}
    </nav>
  )
}
