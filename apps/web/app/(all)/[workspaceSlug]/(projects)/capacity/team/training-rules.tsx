/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { useState } from "react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { useTranslation } from "@plane/i18n";
import { CapacityService } from "@/services/capacity.service";
import { errorMessage } from "../shared/capacity-format.utils";

const service = new CapacityService();
/** Whether this rule can write, in words an administrator can act on. */
function WriterState({ status, email }: { status: string; email: string }) {
  const { t } = useTranslation();
  if (status === "ok") {
    return (
      <p className="text-11 text-secondary">
        {email
          ? t("workshop_planner.team.rules.writes_as", { email })
          : t("workshop_planner.team.rules.writes_as_unknown")}
      </p>
    );
  }
  return (
    <p className="text-11 text-danger-primary">
      {status === "scope_missing"
        ? t("workshop_planner.team.rules.scope_missing")
        : status === "reauthorization_required"
          ? t("workshop_planner.team.rules.reauthorization_required")
          : t("workshop_planner.team.rules.not_connected")}
    </p>
  );
}

export function TrainingRules({
  workspaceSlug,
  onChanged,
}: {
  workspaceSlug: string;
  onChanged: () => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const {
    data,
    error: loadError,
    mutate,
  } = useSWR(["capacity-training-rules", workspaceSlug], () => service.listTrainingRules(workspaceSlug));
  const [rule, setRule] = useState({ label: "", calendar_id: "" });
  const [busy, setBusy] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [error, setError] = useState("");
  // Writing is a separate Google consent, taken by whoever keeps the training
  // calendar. It is deliberately not the trainer connection: that one reads, is
  // granted per trainer, and belongs to somebody else entirely.
  const connectWriter = async (ruleId: string) => {
    setBusy(true);
    setError("");
    try {
      const { authorization_url } = await service.startCalendarWriter(workspaceSlug, ruleId);
      // A separate flag from `busy`, because it is a separate fact: `busy` means
      // a request is in flight and always ends, while this means the page is on
      // its way to Google and is never cleared. Carrying both on one flag meant
      // a path where it never came back.
      setRedirecting(true);
      window.location.href = authorization_url;
    } catch (cause) {
      setError(errorMessage(cause, t("workshop_planner.team.rules.connect_failed")));
    } finally {
      setBusy(false);
    }
  };

  const save = async (removeId?: string) => {
    setBusy(true);
    setError("");
    try {
      if (removeId) await service.deleteTrainingRule(workspaceSlug, removeId);
      else {
        await service.addTrainingRule(workspaceSlug, rule);
        setRule({ label: "", calendar_id: "" });
      }
      await mutate();
      await onChanged();
    } catch (cause) {
      setError(errorMessage(cause, t("workshop_planner.team.rules.save_failed")));
    } finally {
      setBusy(false);
    }
  };
  return (
    <details className="rounded-xl border border-subtle bg-surface-1 p-5">
      <summary className="cursor-pointer text-body-sm-medium">{t("workshop_planner.team.rules.summary")}</summary>
      <p className="my-3 text-body-xs-regular text-secondary">{t("workshop_planner.team.rules.description")}</p>
      {(error || loadError) && (
        <p role="alert" className="text-body-xs-regular text-danger-primary">
          {error || t("workshop_planner.team.rules.load_failed")}
        </p>
      )}
      <ul className="space-y-3">
        {data?.results.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-subtle py-2">
            <div>
              <strong className="text-body-xs-medium">{item.label}</strong>
              <p className="text-body-xs-regular break-all text-secondary">{item.calendar_id}</p>
              <WriterState status={item.writer_status} email={item.writer_email} />
            </div>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                stretch="auto"
                variant={item.writer_status === "ok" ? "secondary" : "primary"}
                disabled={busy || redirecting}
                onClick={() => void connectWriter(item.id)}
                label={
                  item.writer_status === "ok"
                    ? t("workshop_planner.team.rules.change_writer")
                    : t("workshop_planner.team.rules.connect_writer")
                }
              />
              <Button
                size="sm"
                stretch="auto"
                variant="secondary"
                disabled={busy}
                onClick={() => void save(item.id)}
                label={t("workshop_planner.team.rules.remove")}
              />
            </div>
          </li>
        ))}
      </ul>
      <form
        className="mt-4 grid gap-3 md:grid-cols-3"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        {(
          [
            { key: "label", label: t("workshop_planner.team.rules.rule_name") },
            { key: "calendar_id", label: t("workshop_planner.team.rules.calendar_id") },
          ] as const
        ).map((field) => (
          <InputField
            key={field.key}
            size="md"
            orientation="vertical"
            label={field.label}
            required
            type="text"
            autoComplete="off"
            value={rule[field.key]}
            disabled={busy}
            onChange={(event) => setRule({ ...rule, [field.key]: event.target.value })}
          />
        ))}
        <div className="self-end">
          <Button
            type="submit"
            variant="primary"
            size="md"
            stretch="auto"
            disabled={busy || !data}
            label={t("workshop_planner.team.rules.add")}
          />
        </div>
      </form>
    </details>
  );
}
