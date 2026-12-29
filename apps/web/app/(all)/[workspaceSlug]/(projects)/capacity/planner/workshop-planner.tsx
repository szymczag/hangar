/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { TZDate } from "@date-fns/tz";
import { useViewerTimezone } from "../shared/viewer-timezone";
import { v4 as uuidv4 } from "uuid";
import { useEffect, useMemo, useRef, useState } from "react";
import { mutate } from "swr";
import useSWRInfinite from "swr/infinite";
import { PlanToolbar } from "./plan-toolbar";
import { CreateWorkshop } from "./create-workshop";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { Icon } from "@makeplane/propel/components/icon";
import { InputField } from "@makeplane/propel/components/input-field";
import { CalendarOutline, ClockOutline, MembersOutline, SearchOutline, ShieldOutline } from "@makeplane/propel/icons";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { Link } from "react-router";
import { availabilityLabel, errorMessage, formatMinutes, startOfWeek } from "../shared/capacity-format.utils";
import { describeChecklistDates } from "@/components/issues/issue-detail-widgets/workshop-sessions/helper";
import {
  CapacityService,
  type TPlanIssue,
  type TTrainerCapacity,
  type TWorkshopPlanDraft,
  type TWorkshopPlanDraftInput,
  type TWorkshopPlanHold,
} from "@/services/capacity.service";
import { WorkshopPicker, workshopLabel } from "./workshop-picker";
import {
  planSignature,
  canOfferTrainer,
  dateTimeLabel,
  dayLabel,
  findFirstAvailable,
  findWorkshopCandidates,
  groupByDay,
  MAX_SLOTS_PER_TRAINER_PER_DAY,
  noWorkshopFitReason,
  nextBookingMinute,
  planDraftPageKey,
  workItemPath,
  workshopAvailability,
  workshopIdentifier,
  sameLocalDay,
  timeLabel,
  type TFirstAvailable,
  type TStartWindow,
  type TWorkshopCandidate,
} from "./workshop-planner.utils";
import { useIntlLocale } from "../shared/use-intl-locale";

const capacityService = new CapacityService();

/**
 * What makes this plan a different plan.
 *
 * Deliberately not the week on screen. The window used to be part of a draft,
 * so stepping to the next week marked the plan unsaved -- which, with a hold
 * open, meant a save the server refuses and a candidate list that will not let
 * you act. A plan is what has to happen and who could deliver it; when you are
 * looking is the planner's `?week=`, not the plan's.
 */

function NumberField({
  label,
  value,
  onChange,
  disabled = false,
  min = 0,
  max = 1440,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  disabled?: boolean;
  min?: number;
  max?: number;
}) {
  const { t } = useTranslation();
  return (
    <InputField
      size="md"
      orientation="vertical"
      label={label}
      type="number"
      min={min}
      max={max}
      step={15}
      value={value}
      disabled={disabled}
      onChange={(event) => onChange(Math.max(0, Number(event.target.value)))}
      endIcon={<span className="text-11 text-placeholder">{t("workshop_planner.form.minutes_unit")}</span>}
    />
  );
}

export function WorkshopPlanner({
  workspaceSlug,
  trainers,
  weekStart,
  weekEnd,
  onViewWeek,
  capacityState = "ready",
  capacityError,
  onRetry,
}: {
  workspaceSlug: string;
  trainers: TTrainerCapacity[];
  weekStart: Date;
  weekEnd: Date;
  onViewWeek: (start: Date) => void;
  capacityState?: "ready" | "loading" | "error";
  capacityError?: string;
  onRetry?: () => void;
}) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  // Saved plans a page at a time; "Load more" asks for the next one.
  const {
    data: draftPages,
    error: draftsError,
    isValidating: draftsValidating,
    size: draftPageCount,
    setSize: setDraftPageCount,
    mutate: mutateDrafts,
  } = useSWRInfinite(planDraftPageKey(workspaceSlug), ([, slug, offset]) =>
    capacityService.listWorkshopPlanDrafts(slug, offset)
  );
  const drafts = useMemo(() => draftPages?.flatMap((page) => page.results) ?? [], [draftPages]);
  const moreDrafts = Boolean(draftPages?.length && draftPages[draftPages.length - 1].next_offset !== null);
  const loadingMoreDrafts = draftsValidating && draftPageCount > (draftPages?.length ?? 0);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [switchTarget, setSwitchTarget] = useState<{ draft: TWorkshopPlanDraft | null } | null>(null);
  const [scheduleTarget, setScheduleTarget] = useState<{ candidate: TWorkshopCandidate | null } | null>(null);
  const operation = useRef<{ signature: string; key: string } | null>(null);
  const [draftId, setDraftId] = useState<string | null>(null);
  const revision = useRef<number | null>(null);
  const [title, setTitle] = useState("");
  /**
   * The Workshop work item this plan is for.
   *
   * Held alongside `title` rather than instead of it: the title is still what
   * names a saved draft in the picker above, and an exploratory plan has one
   * without having a work item. Attaching a work item adopts its name, so the
   * two do not drift for the common case.
   */
  const [issue, setIssue] = useState<TPlanIssue | null>(null);
  const [scheduling, setScheduling] = useState(false);
  const [durationMinutes, setDurationMinutes] = useState(240);
  const [preparationMinutes, setPreparationMinutes] = useState(0);
  const [travelBeforeMinutes, setTravelBeforeMinutes] = useState(0);
  const [travelAfterMinutes, setTravelAfterMinutes] = useState(0);
  const [trainerIds, setTrainerIds] = useState(() => trainers.map((trainer) => trainer.trainer_id));
  /**
   * Which half of the day to look in.
   *
   * Not part of the draft: it narrows the same plan rather than describing a
   * different one, the way the week does. Saving it would put "I asked about
   * afternoons once" into the plan for good.
   */
  const [startWindow, setStartWindow] = useState<TStartWindow>("any");
  const [saving, setSaving] = useState(false);
  const [hold, setHold] = useState<TWorkshopPlanHold | null>(null);
  const [savedSignature, setSavedSignature] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());
  const searchController = useRef<AbortController | null>(null);
  const [searchState, setSearch] = useState<
    | { state: "idle" }
    | { state: "running"; from: Date; key: string }
    | { state: "done"; result: TFirstAvailable; forTrainer: string | null; key: string }
  >({ state: "idle" });

  const timeZone = useViewerTimezone();
  const selectedTrainerIds = useMemo(() => new Set(trainerIds), [trainerIds]);
  const spec = useMemo(
    () => ({
      trainerIds,
      durationMinutes,
      preparationMinutes,
      travelBeforeMinutes,
      travelAfterMinutes,
      startWindow,
      timeZone,
      notBefore: nextBookingMinute(now),
    }),
    [
      trainerIds,
      durationMinutes,
      preparationMinutes,
      travelBeforeMinutes,
      travelAfterMinutes,
      startWindow,
      now,
      timeZone,
    ]
  );
  // A result belongs to the requirements that produced it, including the viewed week.
  const searchKey = JSON.stringify({
    workspaceSlug,
    draftId,
    week: weekStart.toISOString(),
    ...spec,
    notBefore: undefined,
  });
  const search =
    searchState.state !== "idle" && searchState.key === searchKey ? searchState : { state: "idle" as const };
  useEffect(() => () => searchController.current?.abort(), [searchKey]);
  useEffect(() => {
    const timer = globalThis.setInterval(() => setNow(new Date()), 60_000);
    return () => globalThis.clearInterval(timer);
  }, []);

  const refreshPlanningData = () =>
    Promise.allSettled([
      mutateDrafts(),
      mutate((key) => Array.isArray(key) && key[0] === "capacity" && key[1] === workspaceSlug),
    ]);
  useEffect(() => {
    if (!hold) return;
    const timer = globalThis.setTimeout(
      () => {
        setHold(null);
        setNow(new Date());
        void Promise.allSettled([
          mutateDrafts(),
          mutate((key) => Array.isArray(key) && key[0] === "capacity" && key[1] === workspaceSlug),
        ]);
      },
      Math.max(0, new Date(hold.expires_at).getTime() - Date.now())
    );
    return () => globalThis.clearTimeout(timer);
  }, [hold, mutateDrafts, workspaceSlug]);

  /**
   * Look past the week on screen for the next time this fits.
   *
   * `only` restricts the search to one trainer, which is the same question with
   * a smaller eligible set -- "when could she do it?" rather than "when could
   * anybody?". Passing null asks about everyone currently ticked.
   */
  const findNext = async (only: string | null) => {
    const ids = only ? [only] : trainerIds;
    if (!ids.length) return;
    searchController.current?.abort();
    const controller = new AbortController();
    searchController.current = controller;
    const notBefore = nextBookingMinute(new Date());
    const from = new TZDate(Math.max(weekStart.getTime(), startOfWeek(notBefore, timeZone).getTime()), timeZone);
    setSearch({ state: "running", from, key: searchKey });
    try {
      const result = await findFirstAvailable(
        from,
        { ...spec, trainerIds: ids, notBefore },
        async (windowStart, windowEnd) => {
          const response = await capacityService.getCapacity(
            workspaceSlug,
            windowStart.toISOString(),
            windowEnd.toISOString(),
            ids,
            controller.signal
          );
          return response.trainers;
        },
        {
          signal: controller.signal,
          onProgress: (windowStart) => setSearch({ state: "running", from: windowStart, key: searchKey }),
        }
      );
      if (!controller.signal.aborted) setSearch({ state: "done", result, forTrainer: only, key: searchKey });
    } catch (error: unknown) {
      if (controller.signal.aborted) return;
      setSearch({ state: "idle" });
      setToast({
        type: "error",
        title: t("workshop_planner.toasts.search_failed_title"),
        message: errorMessage(error, t("workshop_planner.toasts.search_failed_message")),
      });
    }
  };

  const candidates = useMemo(
    () => (capacityState === "ready" ? findWorkshopCandidates(trainers, weekStart, weekEnd, spec) : []),
    [capacityState, trainers, weekStart, weekEnd, spec]
  );
  const availability = useMemo(
    () => workshopAvailability(trainers, weekStart, weekEnd, spec),
    [trainers, weekStart, weekEnd, spec]
  );
  const candidateDays = useMemo(() => groupByDay(candidates, timeZone), [candidates, timeZone]);
  /**
   * Ticked trainers the search skips, so the empty space under their name is
   * explained rather than read as a full week.
   */
  const unofferedTrainers = useMemo(
    () => trainers.filter((trainer) => selectedTrainerIds.has(trainer.trainer_id) && !canOfferTrainer(trainer)),
    [trainers, selectedTrainerIds]
  );

  /**
   * A held plan is frozen, because the server freezes it: `PUT /capacity/plans/`
   * answers 409 while a hold is active, so that the block someone is holding
   * still means what it said when they took it. The form reflects that rather
   * than letting you type into fields whose save is guaranteed to be refused.
   */
  const isHeld = Boolean(hold);
  const busy = saving || scheduling;
  const formLocked = isHeld || busy;
  const validDuration = Number.isInteger(durationMinutes) && durationMinutes >= 15 && durationMinutes <= 10080;
  const validBuffers = [preparationMinutes, travelBeforeMinutes, travelAfterMinutes].every(
    (value) => Number.isInteger(value) && value >= 0 && value <= 1440
  );
  const validPlan = validDuration && validBuffers;

  const payload = (): TWorkshopPlanDraftInput => ({
    title: title.trim(),
    duration_minutes: durationMinutes,
    preparation_minutes: preparationMinutes,
    travel_before_minutes: travelBeforeMinutes,
    travel_after_minutes: travelAfterMinutes,
    trainer_ids: trainerIds,
    issue_id: issue?.id ?? null,
  });
  const planNeedsSaving = savedSignature !== planSignature(payload());

  const loadDraft = (draft: TWorkshopPlanDraft) => {
    searchController.current?.abort();
    setSearch({ state: "idle" });
    setDraftId(draft.id);
    revision.current = draft.revision;
    setTitle(draft.title);
    setIssue(draft.issue);
    setDurationMinutes(draft.duration_minutes);
    setPreparationMinutes(draft.preparation_minutes);
    setTravelBeforeMinutes(draft.travel_before_minutes);
    setTravelAfterMinutes(draft.travel_after_minutes);
    setTrainerIds(draft.trainer_ids.filter((id) => trainers.some((trainer) => trainer.trainer_id === id)));
    setHold(draft.hold);
    setSavedSignature(
      planSignature({
        title: draft.title,
        duration_minutes: draft.duration_minutes,
        preparation_minutes: draft.preparation_minutes,
        travel_before_minutes: draft.travel_before_minutes,
        travel_after_minutes: draft.travel_after_minutes,
        trainer_ids: draft.trainer_ids.filter((id) => trainers.some((trainer) => trainer.trainer_id === id)),
        issue_id: draft.issue?.id ?? null,
      })
    );
  };

  const reset = () => {
    searchController.current?.abort();
    setSearch({ state: "idle" });
    setStartWindow("any");
    setDraftId(null);
    revision.current = null;
    setTitle("");
    setIssue(null);
    setDurationMinutes(240);
    setPreparationMinutes(0);
    setTravelBeforeMinutes(0);
    setTravelAfterMinutes(0);
    setTrainerIds(trainers.map((trainer) => trainer.trainer_id));
    setHold(null);
    setSavedSignature(null);
  };

  const persistDraft = async (fallbackTitle?: string) => {
    const input = { ...payload(), title: title.trim() || fallbackTitle || t("workshop_planner.plan.default_title") };
    const saved =
      draftId && revision.current !== null
        ? hold
          ? await capacityService.updatePlanMetadata(workspaceSlug, draftId, revision.current, {
              title: input.title,
              issue_id: input.issue_id,
            })
          : await capacityService.updateWorkshopPlanDraft(workspaceSlug, draftId, revision.current, input)
        : await capacityService.createWorkshopPlanDraft(workspaceSlug, input);
    loadDraft(saved);
    return saved;
  };

  const saveDraft = async () => {
    if (!trainerIds.length || !validPlan || busy) return;
    setSaving(true);
    try {
      await persistDraft();
      await mutateDrafts();
      setToast({
        type: "success",
        title: t("workshop_planner.toasts.saved_title"),
        message: t("workshop_planner.toasts.saved_message"),
      });
    } catch (error: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.toasts.not_saved_title"),
        message: errorMessage(error, t("workshop_planner.try_again")),
      });
    } finally {
      setSaving(false);
    }
  };

  const deleteDraft = async () => {
    if (!draftId) return;
    setSaving(true);
    try {
      await capacityService.deleteWorkshopPlanDraft(workspaceSlug, draftId);
      setConfirmDelete(false);
      reset();
      await refreshPlanningData();
    } catch (error: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.toasts.not_deleted_title"),
        message: errorMessage(error, t("workshop_planner.try_again")),
      });
    } finally {
      setSaving(false);
    }
  };

  const holdCandidate = async (candidate: TWorkshopCandidate) => {
    if (formLocked || !validPlan || capacityState !== "ready") return;
    if (new Date(candidate.blockedStartsAt).getTime() <= Date.now()) {
      setNow(new Date());
      setToast({
        type: "error",
        title: t("workshop_planner.toasts.later_title"),
        message: t("workshop_planner.toasts.later_message"),
      });
      return;
    }
    setSaving(true);
    try {
      // Hold against the revision returned by this save.
      const saved =
        planNeedsSaving || !draftId || revision.current === null
          ? await persistDraft(
              t("workshop_planner.plan.held_default_title", {
                start: dateTimeLabel(candidate.workshopStartsAt, locale, timeZone),
              })
            )
          : { id: draftId, revision: revision.current };
      const result = await capacityService.holdWorkshopPlan(
        workspaceSlug,
        saved.id,
        saved.revision,
        candidate.trainerId,
        candidate.workshopStartsAt
      );
      setHold(result.hold);
      revision.current = result.revision;
      setSearch({ state: "idle" });
      searchController.current?.abort();
      await refreshPlanningData();
      setToast({
        type: "success",
        title: t("workshop_planner.toasts.held_title"),
        message: t("workshop_planner.toasts.held_message"),
      });
    } catch (error: unknown) {
      await refreshPlanningData();
      setToast({
        type: "error",
        title: t("workshop_planner.toasts.hold_failed_title"),
        message: errorMessage(error, t("workshop_planner.toasts.hold_failed_message")),
      });
    } finally {
      setSaving(false);
    }
  };

  /**
   * Spend the hold. The server appends the session, assigns the trainer and
   * marks the hold scheduled in one transaction, so there is nothing to undo
   * here if it refuses -- and on a refusal the hold is deliberately left alone.
   */
  const scheduleHold = async () => {
    if (!issue || busy) return;
    setScheduling(true);
    try {
      const saved =
        planNeedsSaving || !draftId || revision.current === null
          ? await persistDraft()
          : { id: draftId, revision: revision.current };
      const candidate = scheduleTarget?.candidate;
      const signature = JSON.stringify([saved.id, saved.revision, candidate?.trainerId, candidate?.workshopStartsAt]);
      if (operation.current?.signature !== signature) operation.current = { signature, key: uuidv4() };
      const result = await capacityService.scheduleWorkshopPlan(workspaceSlug, saved.id, saved.revision, {
        idempotency_key: operation.current.key,
        ...(candidate ? { trainer_id: candidate.trainerId, workshop_starts_at: candidate.workshopStartsAt } : {}),
      });
      operation.current = null;
      setScheduleTarget(null);
      revision.current = result.revision;
      setHold(null);
      await refreshPlanningData();
      setToast({
        type: "success",
        title: t("workshop_planner.toasts.scheduled_title"),
        message: [
          t("workshop_planner.toasts.scheduled_message", {
            trainer: hold?.trainer_name ?? t("workshop_planner.toasts.the_trainer"),
            workshop: workshopLabel(result.issue),
          }),
          describeChecklistDates(result.checklist_dates, t),
        ]
          .filter(Boolean)
          .join(" "),
        actionItems: [
          {
            label: t("workshop_planner.open_work_item", { identifier: workshopIdentifier(result.issue) }),
            href: workItemPath(workspaceSlug, result.issue),
          },
        ],
      });
    } catch (error: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.toasts.not_scheduled_title"),
        message: errorMessage(error, t("workshop_planner.toasts.not_scheduled_message")),
      });
    } finally {
      setScheduling(false);
    }
  };

  const releaseHold = async () => {
    if (!draftId) return;
    setSaving(true);
    try {
      const result = await capacityService.releaseWorkshopPlanHold(workspaceSlug, draftId);
      setHold(null);
      revision.current = result.revision;
      await refreshPlanningData();
    } catch (error: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.toasts.not_released_title"),
        message: errorMessage(error, t("workshop_planner.try_again")),
      });
    } finally {
      setSaving(false);
    }
  };

  // The trainer the session being scheduled is for: the chosen slot's, else the held one's.
  const scheduleTrainerId = scheduleTarget?.candidate?.trainerId ?? hold?.trainer_id;
  const scheduleTime = scheduleTarget?.candidate
    ? { startsAt: scheduleTarget.candidate.workshopStartsAt, endsAt: scheduleTarget.candidate.workshopEndsAt }
    : hold
      ? { startsAt: hold.workshop_starts_at, endsAt: hold.workshop_ends_at }
      : undefined;
  const scheduleTrainerIds = scheduleTrainerId ? [scheduleTrainerId] : [];

  const dirty =
    savedSignature !== null
      ? planNeedsSaving
      : Boolean(
          title ||
          issue ||
          durationMinutes !== 240 ||
          preparationMinutes ||
          travelBeforeMinutes ||
          travelAfterMinutes ||
          trainerIds.length !== trainers.length ||
          trainers.some((trainer) => !selectedTrainerIds.has(trainer.trainer_id))
        );
  const selectPlan = (draft: TWorkshopPlanDraft | null) => {
    if (dirty) setSwitchTarget({ draft });
    else if (draft) loadDraft(draft);
    else reset();
  };
  const finishSwitch = () => {
    const next = switchTarget?.draft;
    if (next) loadDraft(next);
    else reset();
    setSwitchTarget(null);
  };

  // The same two buttons repeat on every slot card, so each is named for its slot.
  const slotNames = (candidate: TWorkshopCandidate) => ({
    trainer: candidate.trainerName,
    day: dayLabel(candidate.workshopStartsAt, locale, timeZone),
    start: timeLabel(candidate.workshopStartsAt, locale, timeZone),
    end: timeLabel(candidate.workshopEndsAt, locale, timeZone),
  });

  return (
    <section className="overflow-hidden rounded-xl border border-subtle bg-surface-1">
      <PlanToolbar
        workspaceSlug={workspaceSlug}
        drafts={drafts}
        currentId={draftId}
        dirty={dirty}
        busy={busy}
        canSave={validPlan && trainerIds.length > 0}
        onSave={saveDraft}
        onSelect={selectPlan}
        onDelete={() => setConfirmDelete(true)}
        loadError={Boolean(draftsError)}
        hasMore={moreDrafts}
        loadingMore={loadingMoreDrafts}
        onRetry={() => void mutateDrafts()}
        onLoadMore={() => void setDraftPageCount(draftPageCount + 1)}
      />
      <ConfirmDialog
        isOpen={confirmDelete}
        handleClose={() => {
          if (!busy) setConfirmDelete(false);
        }}
        handleSubmit={deleteDraft}
        isSubmitting={saving}
        title={t("workshop_planner.plans.delete.title", {
          title: drafts.find((draft) => draft.id === draftId)?.title ?? title,
        })}
        content={t("workshop_planner.plans.delete.content")}
        primaryButtonText={{
          default: t("workshop_planner.plans.delete.confirm"),
          loading: t("workshop_planner.plans.delete.loading"),
        }}
      />
      <Dialog
        open={switchTarget !== null}
        onOpenChange={(open) => {
          if (!open && !busy) setSwitchTarget(null);
        }}
      >
        <DialogContent size="sm">
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>{t("workshop_planner.plan.switch_title")}</DialogTitle>
                <DialogDescription>{t("workshop_planner.plan.switch_description")}</DialogDescription>
              </DialogHeading>
            </DialogHeader>
          </DialogMain>
          <DialogActions>
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              label={t("workshop_planner.cancel")}
              disabled={busy}
              onClick={() => setSwitchTarget(null)}
            />
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              label={t("workshop_planner.plan.discard")}
              disabled={busy}
              onClick={finishSwitch}
            />
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              label={t("workshop_planner.plan.save_and_switch")}
              loading={saving}
              disabled={busy || !validPlan}
              onClick={async () => {
                setSaving(true);
                try {
                  await persistDraft();
                  await mutateDrafts();
                  finishSwitch();
                } catch (error) {
                  setToast({
                    type: "error",
                    title: t("workshop_planner.toasts.not_saved_title"),
                    message: errorMessage(error, t("workshop_planner.try_again")),
                  });
                } finally {
                  setSaving(false);
                }
              }}
            />
          </DialogActions>
        </DialogContent>
      </Dialog>
      <Dialog
        open={scheduleTarget !== null}
        onOpenChange={(open) => {
          if (!open && !busy) setScheduleTarget(null);
        }}
      >
        <DialogContent size="sm">
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>{t("workshop_planner.plan.schedule_title")}</DialogTitle>
                <DialogDescription>{t("workshop_planner.plan.schedule_description")}</DialogDescription>
              </DialogHeading>
            </DialogHeader>
            <DialogBody>
              <div className="space-y-4">
                <WorkshopPicker workspaceSlug={workspaceSlug} value={issue} onChange={setIssue} disabled={busy} />
                {/* Not beside a chosen Workshop, also one just created: a second press would make another. */}
                {!issue && (
                  <CreateWorkshop
                    workspaceSlug={workspaceSlug}
                    title={title}
                    trainerIds={scheduleTrainerIds}
                    time={scheduleTime}
                    disabled={busy}
                    // It can be reported late, after another one was chosen.
                    onCreated={(created) => setIssue((chosen) => chosen ?? created)}
                  />
                )}
              </div>
            </DialogBody>
          </DialogMain>
          <DialogActions>
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              label={t("workshop_planner.cancel")}
              disabled={busy}
              onClick={() => setScheduleTarget(null)}
            />
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              label={t("workshop_planner.plan.confirm")}
              disabled={!issue || busy}
              loading={scheduling}
              onClick={scheduleHold}
            />
          </DialogActions>
        </DialogContent>
      </Dialog>

      <div className="grid gap-0 xl:grid-cols-[380px_1fr]">
        <div className="space-y-5 border-b border-subtle p-5 xl:border-r xl:border-b-0">
          <WorkshopPicker
            workspaceSlug={workspaceSlug}
            value={issue}
            disabled={busy}
            onChange={(next) => {
              setIssue(next);
              // Adopt the work item's name unless the coordinator has already
              // named the draft something of their own.
              if (next && (!title.trim() || title === issue?.name)) setTitle(next.name);
            }}
          />
          <InputField
            size="md"
            orientation="vertical"
            label={t("workshop_planner.form.plan_name")}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder={t("workshop_planner.form.plan_name_placeholder")}
            maxLength={255}
            disabled={busy}
          />
          <div className="grid grid-cols-2 gap-3">
            <NumberField
              label={t("workshop_planner.form.duration")}
              value={durationMinutes}
              onChange={setDurationMinutes}
              disabled={formLocked}
              min={15}
              max={10080}
            />
            <NumberField
              label={t("workshop_planner.form.preparation")}
              value={preparationMinutes}
              onChange={setPreparationMinutes}
              disabled={formLocked}
            />
            <NumberField
              label={t("workshop_planner.form.travel_before")}
              value={travelBeforeMinutes}
              onChange={setTravelBeforeMinutes}
              disabled={formLocked}
            />
            <NumberField
              label={t("workshop_planner.form.travel_after")}
              value={travelAfterMinutes}
              onChange={setTravelAfterMinutes}
              disabled={formLocked}
            />
          </div>
          <div
            className="rounded-lg border border-accent-subtle bg-layer-2 p-3"
            aria-label={t("workshop_planner.form.time_needed")}
            aria-live="polite"
          >
            <p className="text-body-xs-medium text-secondary">{t("workshop_planner.form.booking_title")}</p>
            <p className="mt-1 text-h4-semibold text-primary tabular-nums">
              {formatMinutes(availability.requiredMinutes)}
            </p>
            <p className="mt-1 text-body-xs-regular text-secondary">
              {t("workshop_planner.form.booking_detail", {
                workshop: formatMinutes(durationMinutes),
                buffers: formatMinutes(availability.bufferMinutes),
              })}
            </p>
            {!validDuration ? (
              <p role="alert" className="mt-2 text-11 text-danger-primary">
                {t("workshop_planner.form.invalid_duration")}
              </p>
            ) : null}
            {!validBuffers ? (
              <p role="alert" className="mt-2 text-11 text-danger-primary">
                {t("workshop_planner.form.invalid_buffers")}
              </p>
            ) : null}
          </div>
          <fieldset>
            <legend className="text-body-xs-medium text-secondary">{t("workshop_planner.form.start")}</legend>
            <div className="mt-1 flex rounded-md border border-subtle bg-surface-2 p-0.5">
              {(
                [
                  ["any", t("workshop_planner.form.any_time")],
                  ["morning", t("workshop_planner.form.morning")],
                  ["afternoon", t("workshop_planner.form.afternoon")],
                ] as Array<[TStartWindow, string]>
              ).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={startWindow === value}
                  disabled={busy}
                  onClick={() => setStartWindow(value)}
                  className={`flex-1 rounded px-2 py-1 text-11 ${
                    startWindow === value ? "shadow-xs bg-surface-1 font-medium text-primary" : "text-secondary"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="flex items-center gap-2 text-body-xs-medium text-secondary">
              <MembersOutline className="size-3.5" /> {t("workshop_planner.form.eligible_trainers")}
            </legend>
            <div className="mt-2 space-y-1.5">
              {trainers.map((trainer) => (
                <div
                  key={trainer.trainer_id}
                  className={`flex items-center gap-2 rounded-md pr-2 text-body-xs-regular ${
                    isHeld ? "opacity-60" : "hover:bg-surface-2"
                  }`}
                >
                  <div className="min-w-0 flex-1 truncate">
                    <Checkbox
                      label={trainer.display_name}
                      stretch="full"
                      checked={selectedTrainerIds.has(trainer.trainer_id)}
                      disabled={formLocked}
                      onCheckedChange={() =>
                        setTrainerIds((current) =>
                          current.includes(trainer.trainer_id)
                            ? current.filter((id) => id !== trainer.trainer_id)
                            : [...current, trainer.trainer_id]
                        )
                      }
                    />
                  </div>
                  {canOfferTrainer(trainer) ? (
                    <span className="text-11 text-placeholder">{trainer.timezone}</span>
                  ) : (
                    <span className="text-11 text-warning-primary">
                      {availabilityLabel(trainer.availability_status, t)}
                    </span>
                  )}
                  <button
                    type="button"
                    aria-label={t("workshop_planner.trainers.when", { name: trainer.display_name })}
                    title={
                      canOfferTrainer(trainer)
                        ? t("workshop_planner.form.when_title", { name: trainer.display_name })
                        : t("workshop_planner.form.when_no_calendar", { name: trainer.display_name })
                    }
                    disabled={busy || isHeld || !validPlan || search.state === "running" || !canOfferTrainer(trainer)}
                    onClick={() => void findNext(trainer.trainer_id)}
                    className="shrink-0 rounded px-1.5 py-0.5 text-11 text-accent-primary hover:bg-surface-2 disabled:opacity-50"
                  >
                    {t("workshop_planner.form.when")}
                  </button>
                </div>
              ))}
            </div>
          </fieldset>
        </div>

        <div className="p-5">
          {hold ? (
            <div className="bg-accent-secondary/10 mb-5 flex flex-col gap-3 rounded-lg border border-accent-subtle p-4 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
              <div className="flex gap-3">
                <ShieldOutline className="mt-0.5 size-5 shrink-0 text-accent-primary" />
                <div>
                  <h3 className="text-body-sm-medium text-primary">
                    {t("workshop_planner.plan.held_for", { trainer: hold.trainer_name })}
                  </h3>
                  <p className="mt-1 text-body-xs-regular text-secondary">
                    {t("workshop_planner.plan.hold_window", {
                      start: dateTimeLabel(hold.workshop_starts_at, locale, timeZone),
                      end: new Date(hold.workshop_ends_at).toLocaleTimeString(locale, {
                        timeStyle: "short",
                        timeZone,
                      }),
                      expires: dateTimeLabel(hold.expires_at, locale, timeZone),
                    })}
                  </p>
                  <p className="mt-1 text-11 text-placeholder">
                    {issue
                      ? t("workshop_planner.plan.hold_next_attached", { workshop: workshopLabel(issue) })
                      : t("workshop_planner.plan.hold_next_unattached")}
                  </p>
                  {issue ? (
                    <Link
                      to={workItemPath(workspaceSlug, issue)}
                      className="mt-1 inline-block text-11 text-accent-primary hover:underline"
                    >
                      {t("workshop_planner.open_work_item", { identifier: workshopIdentifier(issue) })}
                    </Link>
                  ) : null}
                </div>
              </div>
              <div className="flex shrink-0 flex-wrap gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  stretch="auto"
                  label={t("workshop_planner.plan.release")}
                  disabled={saving || scheduling}
                  onClick={releaseHold}
                />
                <Button
                  variant="primary"
                  size="sm"
                  stretch="auto"
                  label={t("workshop_planner.plan.schedule")}
                  icon={<Icon icon={CalendarOutline} />}
                  loading={scheduling}
                  disabled={saving || scheduling}
                  onClick={() => setScheduleTarget({ candidate: null })}
                />
              </div>
              <p className="text-11 text-secondary sm:basis-full">{t("workshop_planner.plan.one_plan")}</p>
            </div>
          ) : null}
          {!isHeld ? (
            <>
              {unofferedTrainers.length > 0 && (
                <p role="alert" className="mb-3 rounded border border-subtle p-3 text-body-xs-regular text-secondary">
                  {t("workshop_planner.plan.unoffered", {
                    trainers: unofferedTrainers
                      .map(
                        (trainer) => `${trainer.display_name} (${availabilityLabel(trainer.availability_status, t)})`
                      )
                      .join(", "),
                  })}
                </p>
              )}
              <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <h3 className="text-body-sm-medium text-primary">{t("workshop_planner.plan.matching_slots")}</h3>
                  <p className="mt-1 text-11 text-secondary">
                    {t("workshop_planner.plan.slots_hint", { count: MAX_SLOTS_PER_TRAINER_PER_DAY, timeZone })}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    stretch="auto"
                    label={t("workshop_planner.plan.find_first")}
                    icon={<Icon icon={SearchOutline} />}
                    loading={search.state === "running"}
                    disabled={busy || !trainerIds.length || !validPlan || search.state === "running"}
                    onClick={() => void findNext(null)}
                  />
                  <span className="rounded-full bg-surface-2 px-2.5 py-1 text-11 text-secondary">
                    {t("workshop_planner.plans.options_count", { count: candidates.length })}
                  </span>
                </div>
              </div>

              {search.state === "running" ? (
                <p className="mb-4 rounded-lg border border-subtle bg-layer-2 px-4 py-3 text-11 text-secondary">
                  {t("workshop_planner.plan.searching", {
                    duration: formatMinutes(availability.requiredMinutes),
                    from: dateTimeLabel(search.from.toISOString(), locale, timeZone),
                  })}
                </p>
              ) : null}

              {search.state === "done" ? (
                <div className="mb-4 rounded-lg border border-subtle bg-layer-2 px-4 py-3 text-body-xs-regular">
                  {search.result.found ? (
                    <>
                      <p className="text-primary">
                        {t("workshop_planner.plan.first_found", {
                          trainer: search.result.candidate.trainerName,
                          start: dateTimeLabel(search.result.candidate.workshopStartsAt, locale, timeZone),
                          end: dateTimeLabel(search.result.candidate.workshopEndsAt, locale, timeZone),
                        })}
                      </p>
                      <div className="mt-2">
                        <Button
                          variant="secondary"
                          size="sm"
                          stretch="auto"
                          label={t("workshop_planner.plan.show_week")}
                          onClick={() => {
                            if (search.result.found) {
                              const candidate = search.result.candidate;
                              setTrainerIds((current) =>
                                current.includes(candidate.trainerId) ? current : [...current, candidate.trainerId]
                              );
                              onViewWeek(startOfWeek(new Date(candidate.workshopStartsAt), timeZone));
                            }
                          }}
                        />
                      </div>
                      {search.forTrainer ? (
                        <p className="mt-1 text-secondary">{t("workshop_planner.plan.trainer_only")}</p>
                      ) : null}
                    </>
                  ) : (
                    <div className="text-secondary">
                      <p>
                        {t("workshop_planner.plan.none_found", {
                          date: dateTimeLabel(search.result.searchedUntil.toISOString(), locale, timeZone),
                        })}
                      </p>
                      <p className="mt-1">{noWorkshopFitReason(search.result.availability, spec, formatMinutes, t)}</p>
                    </div>
                  )}
                </div>
              ) : null}
              {capacityState === "error" ? (
                <div role="alert" className="rounded-lg border border-subtle p-4">
                  <p className="text-body-sm-medium">{t("workshop_planner.page.load_failed")}</p>
                  <p className="mt-1 text-body-xs-regular text-secondary">{capacityError}</p>
                  <div className="mt-3">
                    <Button
                      variant="secondary"
                      size="sm"
                      stretch="auto"
                      label={t("workshop_planner.retry")}
                      onClick={onRetry}
                    />
                  </div>
                </div>
              ) : capacityState === "loading" ? (
                <p role="status" className="rounded-lg border border-subtle p-4 text-body-xs-regular text-secondary">
                  {t("workshop_planner.plan.loading_week")}
                </p>
              ) : candidateDays.length ? (
                <div className="space-y-6">
                  {candidateDays.map((group) => (
                    <section
                      key={group.day}
                      aria-label={dayLabel(group.candidates[0].workshopStartsAt, locale, timeZone)}
                    >
                      <h4 className="mb-2 text-11 font-semibold tracking-[0.12em] text-placeholder uppercase">
                        {dayLabel(group.candidates[0].workshopStartsAt, locale, timeZone)}
                      </h4>
                      <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
                        {group.candidates.map((candidate) => (
                          <article
                            key={`${candidate.trainerId}-${candidate.blockedStartsAt}`}
                            className="rounded-lg border border-subtle bg-surface-2 p-4"
                          >
                            <div>
                              <h4 className="text-body-sm-medium text-primary">{candidate.trainerName}</h4>
                              <p className="mt-0.5 text-11 text-placeholder">{candidate.timezone}</p>
                            </div>
                            <div className="mt-4 space-y-2 text-body-xs-regular">
                              <div className="flex items-start gap-2">
                                <CalendarOutline className="mt-0.5 size-3.5 shrink-0 text-accent-primary" />
                                <div>
                                  <span className="block text-11 text-placeholder">
                                    {t("workshop_planner.plan.card_workshop")}
                                  </span>
                                  <span className="text-primary">
                                    {timeLabel(candidate.workshopStartsAt, locale, timeZone)} –{" "}
                                    {timeLabel(candidate.workshopEndsAt, locale, timeZone)}
                                  </span>
                                </div>
                              </div>
                              <div className="flex items-start gap-2">
                                <ClockOutline className="mt-0.5 size-3.5 shrink-0 text-secondary" />
                                <div>
                                  <span className="block text-11 text-placeholder">
                                    {t("workshop_planner.plan.card_blocked")}
                                  </span>
                                  <span className="text-secondary">
                                    {/* Spelled out in full when travel pushes the block onto
                              another day, which the heading above would otherwise
                              contradict. */}
                                    {sameLocalDay(candidate.blockedStartsAt, candidate.workshopStartsAt, timeZone)
                                      ? timeLabel(candidate.blockedStartsAt, locale, timeZone)
                                      : dateTimeLabel(candidate.blockedStartsAt, locale, timeZone)}{" "}
                                    –{" "}
                                    {sameLocalDay(candidate.blockedEndsAt, candidate.workshopStartsAt, timeZone)
                                      ? timeLabel(candidate.blockedEndsAt, locale, timeZone)
                                      : dateTimeLabel(candidate.blockedEndsAt, locale, timeZone)}
                                  </span>
                                </div>
                              </div>
                            </div>
                            <div className="mt-4 flex flex-col gap-2">
                              <Button
                                variant="secondary"
                                size="sm"
                                stretch="full"
                                label={t("workshop_planner.plan.reserve")}
                                aria-label={t("workshop_planner.slots.reserve", slotNames(candidate))}
                                icon={<Icon icon={ShieldOutline} />}
                                disabled={!validPlan || busy}
                                onClick={() => holdCandidate(candidate)}
                              />
                              <Button
                                variant="primary"
                                size="sm"
                                stretch="full"
                                label={t("workshop_planner.plan.schedule")}
                                aria-label={t("workshop_planner.slots.schedule", slotNames(candidate))}
                                disabled={!validPlan || busy}
                                onClick={() => setScheduleTarget({ candidate })}
                              />
                            </div>
                            {planNeedsSaving ? (
                              <p className="mt-2 text-center text-11 text-placeholder">
                                {t("workshop_planner.plan.card_hint")}
                              </p>
                            ) : null}
                          </article>
                        ))}
                      </div>
                    </section>
                  ))}
                </div>
              ) : (
                <div className="grid min-h-48 place-items-center rounded-lg border border-dashed border-subtle bg-surface-2 px-5 text-center">
                  <div>
                    <SearchOutline className="mx-auto size-7 text-placeholder" />
                    <h3 className="mt-2 text-body-sm-medium text-primary">
                      {t("workshop_planner.plan.no_match_title")}
                    </h3>
                    <p className="mt-1 text-body-xs-regular text-secondary">
                      {noWorkshopFitReason(availability, spec, formatMinutes, t)}
                    </p>
                  </div>
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </section>
  );
}
