import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import type { StudioProjectSummary } from '@/api/types'
import { Button, EmptyState, Skeleton, useConfirm, useToast } from '@/components/ui'
import { cx, relativeTime } from '@/lib/util'
import { TrashIcon } from '@/features/gallery/icons'
import { clock } from './model'
import s from './studio.module.css'

export const PROJECTS_KEY = ['studio', 'projects'] as const

/** Every Studio project, newest change first, to open or delete. */
export function Projects({
  current,
  onOpen,
  onNew,
  onDeleted,
  creating,
}: {
  current: string | null
  onOpen: (id: string) => void
  onNew: () => void
  onDeleted: (id: string) => void
  creating: boolean
}) {
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const { data, isLoading, error } = useQuery({
    queryKey: PROJECTS_KEY,
    queryFn: () => api.listStudioProjects(),
    staleTime: 5_000,
  })

  async function remove(project: StudioProjectSummary) {
    const ok = await confirm({
      title: 'Delete this project?',
      body: `“${project.name}” and its edits are deleted. The videos it uses, and any video exported from it, stay in the Gallery.`,
      confirmLabel: 'Delete project',
      tone: 'danger',
    })
    if (!ok) return
    try {
      await api.deleteStudioProject(project.id)
      onDeleted(project.id)
      await client.invalidateQueries({ queryKey: PROJECTS_KEY })
    } catch (failure) {
      toast(failure instanceof Error ? failure.message : 'That project could not be deleted.')
    }
  }

  return (
    <div className={s.projects}>
      <div className={s.projectsHead}>
        <span className={s.projectsTitle}>Projects</span>
        <Button size="sm" variant="primary" loading={creating} onClick={onNew}>
          ＋ New project
        </Button>
      </div>
      {isLoading ? (
        [0, 1, 2].map((row) => <Skeleton key={row} height={64} radius="var(--r-md)" />)
      ) : error ? (
        <EmptyState icon="⚠️" title="Projects could not be loaded">
          {error instanceof Error ? error.message : String(error)}
        </EmptyState>
      ) : !data || data.length === 0 ? (
        <div className={s.projectsEmpty}>
          <EmptyState icon="🎬" title="No projects yet">
            Start one with ＋ New project, or tick videos in the Gallery and press 🎬 Studio.
          </EmptyState>
        </div>
      ) : (
        data.map((project) => (
          <div
            key={project.id}
            className={cx(s.projectRow, project.id === current && s.projectRowOn)}
            role="button"
            tabIndex={0}
            onClick={() => onOpen(project.id)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') onOpen(project.id)
            }}
          >
            <span className={s.projectCover}>
              {project.coverUrl ? <img src={project.coverUrl} alt="" loading="lazy" /> : '🎬'}
            </span>
            <span className={s.projectText}>
              <span className={s.projectName}>{project.name}</span>
              <span className={s.projectMeta}>
                {project.clipCount} clip{project.clipCount === 1 ? '' : 's'} · {clock(project.duration)} ·{' '}
                {relativeTime(new Date(project.updatedAt * 1000).toISOString())}
              </span>
            </span>
            <Button
              size="sm"
              variant="ghost"
              iconOnly
              aria-label={`Delete ${project.name}`}
              title="Delete project"
              onClick={(event) => {
                event.stopPropagation()
                void remove(project)
              }}
            >
              <TrashIcon />
            </Button>
          </div>
        ))
      )}
    </div>
  )
}
