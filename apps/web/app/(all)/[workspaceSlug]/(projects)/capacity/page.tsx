/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useMemo, useState } from "react";
import useSWR, { mutate } from "swr";
import { Button } from "@makeplane/propel/components/button";
import { CheckboxField } from "@makeplane/propel/components/checkbox-field";
import { Icon } from "@makeplane/propel/components/icon";
import { TextButton } from "@makeplane/propel/components/text-button";
import { LinkOutline, UnlinkOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { PageHead } from "@/components/core/page-title";
import { useInstance } from "@/hooks/store/use-instance";
import { CapacityService, type TGoogleCalendar, type TTrainerProfile } from "@/services/capacity.service";
import type { Route } from "./+types/page";
import { bookingHoursSummary, errorMessage } from "./shared/capacity-format.utils";
import { ScheduleEditor } from "./shared/schedule-editor";

const capacityService = new CapacityService();

function BookingHoursSummary({ profile, onManage }: { profile: TTrainerProfile; onManage: () => void }) {
  const { t } = useTranslation();
  return (
    <section className="flex flex-col justify-between gap-4 rounded-lg border border-subtle bg-surface-1 p-4 md:flex-row md:items-center">
      <div>
        <h2 className="text-body-sm-medium">{t("workshop_planner.editor.title", { name: profile.display_name })}</h2>
        <p className="mt-1 text-body-xs-regular text-secondary">{bookingHoursSummary(profile, t)}</p>
        <p className="mt-1 text-11 text-placeholder">
          {t("workshop_planner.my_capacity.booking_hours_note", { timezone: profile.timezone })}
        </p>
      </div>
      <Button
        variant="secondary"
        size="md"
        stretch="auto"
        onClick={onManage}
        label={t("workshop_planner.my_capacity.manage_schedule")}
      />
    </section>
  );
}

function CalendarPicker({
  workspaceSlug,
  calendars,
  selectionRevision,
  onSaved,
}: {
  workspaceSlug: string;
  calendars: TGoogleCalendar[];
  selectionRevision: number;
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const [selected, setSelected] = useState(() => {
    const saved = calendars.filter((item) => item.selected).map((item) => item.id);
    const primary = calendars.find((item) => item.primary && !item.is_training_calendar)?.id;
    return new Set(saved.length || !primary ? saved : [primary]);
  });
  const [saving, setSaving] = useState(false);
  const [showAll, setShowAll] = useState(false);
  // A Google account carries holidays, birthdays, subscribed calendars and
  // whatever a colleague once shared. The ones that answer "when am I busy" are
  // the primary calendar and whatever the trainer has already chosen; the rest
  // are a list to scroll past, so they start folded away.
  const { prominent, rest } = useMemo(() => {
    const primary: TGoogleCalendar[] = [];
    const alsoShown: TGoogleCalendar[] = [];
    const folded: TGoogleCalendar[] = [];
    for (const calendar of calendars) {
      if (calendar.primary) primary.push(calendar);
      else if (selected.has(calendar.id) || calendar.is_training_calendar) alsoShown.push(calendar);
      else folded.push(calendar);
    }
    return { prominent: [...primary, ...alsoShown], rest: folded };
  }, [calendars, selected]);
  const visible = showAll ? [...prominent, ...rest] : prominent;
  const save = async () => {
    setSaving(true);
    try {
      await capacityService.selectCalendars(workspaceSlug, [...selected], selectionRevision);
      setToast({
        type: "success",
        title: t("workshop_planner.my_capacity.calendars.saved.title"),
        message: t("workshop_planner.my_capacity.calendars.saved.message"),
      });
      onSaved();
    } catch (error: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.my_capacity.calendars.not_saved"),
        message: errorMessage(error, t("workshop_planner.my_capacity.try_again")),
      });
    } finally {
      setSaving(false);
    }
  };
  return (
    <section className="rounded-lg border border-subtle bg-surface-1 p-4">
      <div className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-body-sm-medium">{t("workshop_planner.my_capacity.calendars.title")}</h2>
          <p className="mt-1 text-body-xs-regular text-secondary">{t("workshop_planner.my_capacity.calendars.hint")}</p>
        </div>
        <Button
          size="md"
          variant="primary"
          stretch="auto"
          loading={saving}
          disabled={selected.size === 0}
          onClick={save}
          label={t("workshop_planner.my_capacity.calendars.save")}
        />
      </div>
      <div className="grid gap-2 md:grid-cols-2">
        {visible.map((calendar) => (
          <div
            key={calendar.id}
            className={`rounded-md border border-subtle px-3 py-2 ${
              calendar.is_training_calendar ? "opacity-70" : "hover:bg-surface-2"
            }`}
          >
            <CheckboxField
              size="md"
              label={calendar.summary}
              checked={selected.has(calendar.id)}
              disabled={calendar.is_training_calendar}
              onCheckedChange={() =>
                setSelected((current) => {
                  const next = new Set(current);
                  if (next.has(calendar.id)) next.delete(calendar.id);
                  else next.add(calendar.id);
                  return next;
                })
              }
              description={
                calendar.id === calendar.summary && !calendar.is_training_calendar && !calendar.primary ? undefined : (
                  <>
                    {calendar.id === calendar.summary ? null : (
                      <span className="block truncate" title={calendar.id}>
                        {calendar.id}
                      </span>
                    )}
                    {calendar.is_training_calendar ? (
                      <span className="block">
                        {t("workshop_planner.my_capacity.calendars.training_calendar_note")}
                      </span>
                    ) : null}
                    {calendar.primary ? (
                      <span className="block">{t("workshop_planner.my_capacity.calendars.primary")}</span>
                    ) : null}
                  </>
                )
              }
            />
          </div>
        ))}
      </div>
      {rest.length ? (
        <div className="mt-2">
          <TextButton
            variant="primary"
            size="md"
            aria-expanded={showAll}
            onClick={() => setShowAll((value) => !value)}
            label={
              showAll
                ? t("workshop_planner.my_capacity.calendars.show_fewer")
                : t("workshop_planner.my_capacity.calendars.show_more", { count: rest.length })
            }
          />
        </div>
      ) : null}
      {selected.size === 0 ? (
        <p role="alert" className="mt-2 text-11 text-danger-primary">
          {t("workshop_planner.my_capacity.calendars.select_one")}
        </p>
      ) : null}
    </section>
  );
}

/**
 * Whether this trainer's invitations are being recognized, and what to do about it.
 *
 * Its own component because the "not granted" state is the one somebody is
 * actually in when their report reads zero, and it needs room to say what is
 * missing and that nobody else can grant it for them. Inlined, that wording put
 * enough branches into the page to be worth extracting on its own merits.
 */
function TrainingRecognitionPanel({
  enabled,
  busy,
  onConnect,
}: {
  enabled: boolean;
  busy: boolean;
  onConnect: () => void;
}) {
  const { t } = useTranslation();
  return (
    <section
      className={`rounded-lg border p-4 ${
        enabled ? "border-subtle bg-surface-1" : "border-warning-border bg-warning-component-surface-light"
      }`}
    >
      <h2 className="text-body-sm-medium">{t("workshop_planner.my_capacity.recognition.title")}</h2>
      {enabled ? (
        <p className="my-2 text-body-xs-regular text-secondary">{t("workshop_planner.my_capacity.recognition.on")}</p>
      ) : (
        <>
          <p className="my-2 text-body-xs-regular text-secondary">
            <strong className="text-body-xs-medium">{t("workshop_planner.my_capacity.recognition.off_title")}</strong>{" "}
            {t("workshop_planner.my_capacity.recognition.off_body")}
          </p>
          <p className="my-2 text-body-xs-regular text-secondary">
            {t("workshop_planner.my_capacity.recognition.off_grant")}
          </p>
        </>
      )}
      <Button
        variant={enabled ? "secondary" : "primary"}
        size="md"
        stretch="auto"
        loading={busy}
        onClick={onConnect}
        label={
          enabled
            ? t("workshop_planner.my_capacity.recognition.renew")
            : t("workshop_planner.my_capacity.recognition.allow")
        }
      />
    </section>
  );
}

export default function TrainerCapacityPage({ params }: Route.ComponentProps) {
  const workspaceSlug = params.workspaceSlug;
  const { t } = useTranslation();
  const { config } = useInstance();
  const featureEnabled = config?.is_google_calendar_capacity_enabled === true;
  const [editingOwnSchedule, setEditingOwnSchedule] = useState(false);
  const [optingIn, setOptingIn] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const { data: ownProfile, mutate: mutateOwnProfile } = useSWR(
    featureEnabled ? ["capacity-trainer-self", workspaceSlug] : null,
    () => capacityService.getOwnTrainerProfile(workspaceSlug)
  );
  const hasActiveProfile = ownProfile?.status === "active";
  const isConnected = hasActiveProfile && ownProfile?.connection_status === "connected";
  const { data: calendars, mutate: mutateCalendars } = useSWR(
    featureEnabled && isConnected ? ["capacity-calendars", workspaceSlug] : null,
    () => capacityService.listCalendars(workspaceSlug)
  );

  /**
   * Opting in, connecting a calendar and changing booking hours all change what
   * the team ledger and the planner show, but this page renders neither. So it
   * invalidates those cache entries by key rather than subscribing to them
   * through `useCapacityData` -- subscribing would make a personal settings page
   * fetch the whole workspace's capacity to throw it away.
   */
  const refresh = useCallback(async () => {
    await mutateOwnProfile();
    await mutate((key) => Array.isArray(key) && typeof key[0] === "string" && key[0].startsWith("capacity"));
  }, [mutateOwnProfile]);
  const optIn = async () => {
    setOptingIn(true);
    try {
      await capacityService.optIn(workspaceSlug);
      await refresh();
    } finally {
      setOptingIn(false);
    }
  };
  const connect = async (trainingEvents = false) => {
    setConnecting(true);
    try {
      const { authorization_url } = await capacityService.startGoogle(workspaceSlug, trainingEvents);
      window.location.assign(authorization_url);
    } catch (error: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.my_capacity.connect_failed"),
        message: errorMessage(error, t("workshop_planner.my_capacity.try_again")),
      });
      setConnecting(false);
    }
  };
  const disconnect = async () => {
    if (!window.confirm(t("workshop_planner.my_capacity.disconnect_confirm"))) return;
    setDisconnecting(true);
    try {
      await capacityService.disconnectGoogle(workspaceSlug);
      await refresh();
      setToast({
        type: "success",
        title: t("workshop_planner.my_capacity.disconnected.title"),
        message: t("workshop_planner.my_capacity.disconnected.message"),
      });
    } catch (error: unknown) {
      const mayForce =
        typeof error === "object" &&
        error !== null &&
        "can_force_local_disconnect" in error &&
        error.can_force_local_disconnect === true;
      if (mayForce && window.confirm(t("workshop_planner.my_capacity.force_disconnect_confirm"))) {
        await capacityService.disconnectGoogle(workspaceSlug, true);
        await refresh();
      } else {
        setToast({
          type: "error",
          title: t("workshop_planner.my_capacity.still_connected"),
          message: errorMessage(error, t("workshop_planner.my_capacity.try_again_later")),
        });
      }
    } finally {
      setDisconnecting(false);
    }
  };

  if (config && !config.is_google_calendar_capacity_enabled)
    return <NotAuthorizedView section="settings" className="h-auto" />;

  return (
    <div className="h-full overflow-y-auto bg-surface-2">
      <PageHead title={t("workshop_planner.my_capacity.page_title")} />
      <div className="mx-auto flex max-w-[1440px] flex-col gap-5 p-4 md:p-6">
        {/* Opting in used to live in the team ledger's header, which this route
            no longer renders. Without it here a colleague who is not yet a
            trainer would find an empty page and no way off it. */}
        {!hasActiveProfile ? (
          <section className="flex flex-col justify-between gap-4 rounded-xl border border-subtle bg-surface-1 p-5 md:flex-row md:items-center">
            <div>
              <h1 className="text-body-sm-medium text-primary">
                {ownProfile
                  ? t("workshop_planner.my_capacity.not_active_trainer")
                  : t("workshop_planner.my_capacity.not_trainer_yet")}
              </h1>
              <p className="mt-1 text-body-xs-regular text-secondary">
                {t("workshop_planner.my_capacity.opt_in_hint")}
              </p>
            </div>
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              loading={optingIn}
              onClick={optIn}
              label={
                ownProfile
                  ? t("workshop_planner.my_capacity.reactivate")
                  : t("workshop_planner.my_capacity.become_trainer")
              }
            />
          </section>
        ) : null}

        {ownProfile && editingOwnSchedule ? (
          <section
            aria-label={t("workshop_planner.my_capacity.manage_schedule_region")}
            className="flex flex-col gap-4"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-body-sm-medium">{t("workshop_planner.my_capacity.your_booking_hours")}</h2>
              <Button
                variant="secondary"
                size="md"
                stretch="auto"
                onClick={() => setEditingOwnSchedule(false)}
                label={t("workshop_planner.my_capacity.close")}
              />
            </div>
            <ScheduleEditor
              key={`${ownProfile.id}-${ownProfile.schedule_revision}-schedule`}
              profile={ownProfile}
              workspaceSlug={workspaceSlug}
              onSaved={refresh}
            />
          </section>
        ) : null}

        {ownProfile && hasActiveProfile ? (
          <>
            {!editingOwnSchedule ? (
              <BookingHoursSummary profile={ownProfile} onManage={() => setEditingOwnSchedule(true)} />
            ) : null}
            {isConnected && calendars ? (
              <CalendarPicker
                workspaceSlug={workspaceSlug}
                calendars={calendars.calendars}
                selectionRevision={calendars.selection_revision}
                onSaved={async () => {
                  await mutateCalendars();
                  await refresh();
                }}
              />
            ) : (
              <section className="flex flex-col justify-between gap-4 rounded-lg border border-subtle bg-surface-1 p-4 md:flex-row md:items-center">
                <div>
                  <h2 className="text-body-sm-medium">{t("workshop_planner.my_capacity.google_calendar")}</h2>
                  <p className="mt-1 text-body-xs-regular text-secondary">
                    {t("workshop_planner.my_capacity.connect_hint")}
                  </p>
                </div>
                <Button
                  variant="primary"
                  size="md"
                  stretch="auto"
                  loading={connecting}
                  onClick={() => void connect()}
                  icon={<Icon icon={LinkOutline} />}
                  label={t("workshop_planner.my_capacity.connect")}
                />
              </section>
            )}
            {isConnected && (
              <TrainingRecognitionPanel
                enabled={ownProfile.training_events_enabled === true}
                busy={connecting}
                onConnect={() => void connect(true)}
              />
            )}
            {isConnected ? (
              <div className="self-end">
                <TextButton
                  variant="secondary"
                  size="md"
                  disabled={disconnecting}
                  onClick={disconnect}
                  icon={<Icon icon={UnlinkOutline} />}
                  label={
                    disconnecting
                      ? t("workshop_planner.my_capacity.disconnecting")
                      : t("workshop_planner.my_capacity.disconnect")
                  }
                />
              </div>
            ) : null}
          </>
        ) : null}
      </div>
    </div>
  );
}
