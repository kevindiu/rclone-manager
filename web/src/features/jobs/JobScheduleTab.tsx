import { Calendar, Clock } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import {
  buildCronExpression,
  describeCronSchedule,
  formatOrdinal,
  type IntervalUnit,
  type ParsedSchedule,
  parseCronSchedule,
  type ScheduleMode,
} from '../../utils/cron';
import { formatDateTime } from '../../utils/format';

type ActiveScheduleMode = Exclude<ScheduleMode, 'manual'>;

const ACTIVE_MODE_OPTIONS: Array<{ id: ActiveScheduleMode; label: string }> = [
  { id: 'interval', label: 'Every ...' },
  { id: 'daily', label: 'Daily' },
  { id: 'weekly', label: 'Weekly' },
  { id: 'monthly', label: 'Monthly' },
  { id: 'custom', label: 'Cron' },
];

const WEEKDAY_BUTTONS = [
  { value: 0, short: 'Sun' },
  { value: 1, short: 'Mon' },
  { value: 2, short: 'Tue' },
  { value: 3, short: 'Wed' },
  { value: 4, short: 'Thu' },
  { value: 5, short: 'Fri' },
  { value: 6, short: 'Sat' },
];

const HOURS = Array.from({ length: 24 }, (_, i) => i);
const MINUTES = Array.from({ length: 60 }, (_, i) => i);
const MINUTE_INTERVALS = Array.from({ length: 59 }, (_, i) => i + 1);
const HOUR_INTERVALS = Array.from({ length: 23 }, (_, i) => i + 1);
const MONTH_DAYS = Array.from({ length: 31 }, (_, i) => i + 1);

const INTERVAL_SHORTCUTS: Array<{ label: string; unit: IntervalUnit; every: number }> = [
  { label: '15 min', unit: 'minutes', every: 15 },
  { label: '30 min', unit: 'minutes', every: 30 },
  { label: '1 hour', unit: 'hours', every: 1 },
  { label: '6 hours', unit: 'hours', every: 6 },
  { label: '12 hours', unit: 'hours', every: 12 },
];

const DAILY_TIME_CHIPS = [
  { label: '00:00', hour: 0, minute: 0 },
  { label: '02:00', hour: 2, minute: 0 },
  { label: '03:00', hour: 3, minute: 0 },
  { label: '12:00', hour: 12, minute: 0 },
  { label: '22:00', hour: 22, minute: 0 },
];

const CUSTOM_PRESETS = [
  { label: 'Every 15m', expr: '*/15 * * * *' },
  { label: 'Hourly', expr: '0 * * * *' },
  { label: 'Daily 02:00', expr: '0 2 * * *' },
  { label: 'Weekdays 03:00', expr: '0 3 * * 1-5' },
  { label: '1st of month', expr: '0 4 1 * *' },
];

export function JobScheduleTab({
  schedule,
  setSchedule,
  timezone,
  cronError,
  cronPreview,
}: {
  schedule: string;
  setSchedule: (v: string) => void;
  timezone: string;
  cronError: string;
  cronPreview: string[];
}) {
  const [state, setState] = useState<ParsedSchedule>(() => parseCronSchedule(schedule));
  const lastActiveModeRef = useRef<ActiveScheduleMode>(
    state.mode === 'manual' ? 'daily' : state.mode
  );

  useEffect(() => {
    const trimmed = schedule.trim();
    if (buildCronExpression(state) !== trimmed) {
      const parsed = parseCronSchedule(trimmed);
      if (parsed.mode !== 'manual') {
        lastActiveModeRef.current = parsed.mode;
      }
      setState(parsed);
    }
  }, [schedule, state]);

  const updateState = (updater: (prev: ParsedSchedule) => ParsedSchedule) => {
    setState((prev) => {
      const next = updater(prev);
      if (next.mode !== 'manual') {
        lastActiveModeRef.current = next.mode;
      }
      setSchedule(buildCronExpression(next));
      return next;
    });
  };

  const isScheduled = state.mode !== 'manual';

  const handleToggleScheduled = () => {
    if (isScheduled) {
      updateState((prev) => ({ ...prev, mode: 'manual' }));
      return;
    }
    const restoreMode = lastActiveModeRef.current;
    updateState((prev) => {
      if (restoreMode === 'custom') {
        return { ...prev, mode: 'custom', customExpr: prev.customExpr || '0 2 * * *' };
      }
      return { ...prev, mode: restoreMode };
    });
  };

  const handleModeChange = (nextMode: ActiveScheduleMode) => {
    updateState((prev) => {
      if (nextMode === 'custom') {
        const currentExpr = buildCronExpression(prev) || schedule.trim() || '0 2 * * *';
        return { ...prev, mode: 'custom', customExpr: currentExpr };
      }
      if (nextMode === 'interval') {
        const maxVal = prev.intervalUnit === 'minutes' ? 59 : 23;
        const clamped = Math.max(1, Math.min(maxVal, prev.intervalEvery || 6));
        return { ...prev, mode: 'interval', intervalEvery: clamped };
      }
      return { ...prev, mode: nextMode };
    });
  };

  const toggleWeekday = (day: number) => {
    updateState((prev) => {
      const exists = prev.weekdays.includes(day);
      if (exists && prev.weekdays.length === 1) {
        return prev;
      }
      const weekdays = exists
        ? prev.weekdays.filter((d) => d !== day)
        : [...prev.weekdays, day].sort((a, b) => a - b);
      return { ...prev, mode: 'weekly', weekdays };
    });
  };

  const renderTimePicker = (mode: 'daily' | 'weekly' | 'monthly') => (
    <div className="inline-flex items-center gap-1.5 text-xs">
      <span className="text-slate-400">at</span>
      <select
        value={state.hour}
        onChange={(e) => {
          const hour = Number(e.target.value);
          updateState((prev) => ({ ...prev, mode, hour }));
        }}
        aria-label="Schedule hour"
        className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 font-mono text-slate-100 focus:outline-none focus:border-sky-500"
      >
        {HOURS.map((h) => (
          <option key={h} value={h}>
            {String(h).padStart(2, '0')}
          </option>
        ))}
      </select>
      <span className="text-slate-500">:</span>
      <select
        value={state.minute}
        onChange={(e) => {
          const minute = Number(e.target.value);
          updateState((prev) => ({ ...prev, mode, minute }));
        }}
        aria-label="Schedule minute"
        className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 font-mono text-slate-100 focus:outline-none focus:border-sky-500"
      >
        {MINUTES.map((m) => (
          <option key={m} value={m}>
            {String(m).padStart(2, '0')}
          </option>
        ))}
      </select>
    </div>
  );

  const weekdayKey = [...state.weekdays].sort((a, b) => a - b).join(',');
  const intervalValues = state.intervalUnit === 'minutes' ? MINUTE_INTERVALS : HOUR_INTERVALS;
  const clampedIntervalEvery = Math.max(
    1,
    Math.min(state.intervalUnit === 'minutes' ? 59 : 23, state.intervalEvery || 1)
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3 p-3.5 rounded-xl bg-slate-950 border border-slate-800">
        <div className="min-w-0">
          <div className="text-sm font-medium text-slate-100">Automatic Schedule</div>
          <div className="text-xs text-slate-400 truncate">
            {isScheduled
              ? `${describeCronSchedule(schedule)} (${timezone})`
              : 'Off — manual only (trigger via Run Now)'}
          </div>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={isScheduled}
          onClick={handleToggleScheduled}
          className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${
            isScheduled ? 'bg-sky-500' : 'bg-slate-700'
          }`}
        >
          <span
            className={`inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${
              isScheduled ? 'translate-x-6' : 'translate-x-1'
            }`}
          />
        </button>
      </div>

      {isScheduled && (
        <>
          <div
            role="tablist"
            aria-label="Schedule frequency"
            className="grid grid-cols-5 gap-1 p-1 rounded-xl bg-slate-950 border border-slate-800"
          >
            {ACTIVE_MODE_OPTIONS.map((opt) => {
              const active = state.mode === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => handleModeChange(opt.id)}
                  className={`px-2 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                    active
                      ? 'bg-sky-500/20 text-sky-300 border border-sky-500/40'
                      : 'text-slate-400 hover:text-slate-200 border border-transparent'
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

          {state.mode === 'interval' && (
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-slate-300 font-medium">Run every</span>
                <select
                  value={clampedIntervalEvery}
                  onChange={(e) =>
                    updateState((prev) => ({
                      ...prev,
                      mode: 'interval',
                      intervalEvery: Number(e.target.value),
                    }))
                  }
                  aria-label="Interval count"
                  className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 font-mono text-slate-100 focus:outline-none focus:border-sky-500"
                >
                  {intervalValues.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>

                <select
                  value={state.intervalUnit}
                  onChange={(e) => {
                    const unit = e.target.value as IntervalUnit;
                    updateState((prev) => ({
                      ...prev,
                      mode: 'interval',
                      intervalUnit: unit,
                      intervalEvery:
                        unit === 'hours'
                          ? Math.min(
                              23,
                              Math.max(1, prev.intervalEvery > 23 ? 6 : prev.intervalEvery)
                            )
                          : Math.min(59, Math.max(1, prev.intervalEvery)),
                    }));
                  }}
                  aria-label="Interval unit"
                  className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-slate-100 focus:outline-none focus:border-sky-500"
                >
                  <option value="minutes">
                    {clampedIntervalEvery === 1 ? 'minute' : 'minutes'}
                  </option>
                  <option value="hours">{clampedIntervalEvery === 1 ? 'hour' : 'hours'}</option>
                </select>

                {state.intervalUnit === 'hours' && (
                  <div className="inline-flex items-center gap-1.5">
                    <span className="text-slate-400">at minute</span>
                    <select
                      value={state.minute}
                      onChange={(e) =>
                        updateState((prev) => ({
                          ...prev,
                          mode: 'interval',
                          minute: Number(e.target.value),
                        }))
                      }
                      aria-label="Hourly offset minute"
                      className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 font-mono text-slate-100 focus:outline-none focus:border-sky-500"
                    >
                      {MINUTES.map((m) => (
                        <option key={m} value={m}>
                          :{String(m).padStart(2, '0')}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] text-slate-500 mr-1">Quick:</span>
                {INTERVAL_SHORTCUTS.map((s) => {
                  const active = state.intervalUnit === s.unit && clampedIntervalEvery === s.every;
                  return (
                    <button
                      key={s.label}
                      type="button"
                      onClick={() =>
                        updateState((prev) => ({
                          ...prev,
                          mode: 'interval',
                          intervalUnit: s.unit,
                          intervalEvery: s.every,
                        }))
                      }
                      className={`px-2.5 py-1 rounded-md text-xs border transition-colors ${
                        active
                          ? 'bg-sky-500/20 border-sky-500/50 text-sky-300'
                          : 'bg-slate-900 border-slate-800 hover:bg-slate-800 text-slate-300'
                      }`}
                    >
                      {s.label}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {state.mode === 'daily' && (
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-slate-300 font-medium">Run every day</span>
                {renderTimePicker('daily')}
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] text-slate-500 mr-1">Quick:</span>
                {DAILY_TIME_CHIPS.map((t) => {
                  const active = state.hour === t.hour && state.minute === t.minute;
                  return (
                    <button
                      key={t.label}
                      type="button"
                      onClick={() =>
                        updateState((prev) => ({
                          ...prev,
                          mode: 'daily',
                          hour: t.hour,
                          minute: t.minute,
                        }))
                      }
                      className={`px-2.5 py-1 rounded-md text-xs font-mono border transition-colors ${
                        active
                          ? 'bg-sky-500/20 border-sky-500/50 text-sky-300'
                          : 'bg-slate-900 border-slate-800 hover:bg-slate-800 text-slate-300'
                      }`}
                    >
                      {t.label}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {state.mode === 'weekly' && (
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-3">
              <div className="grid grid-cols-7 gap-1.5">
                {WEEKDAY_BUTTONS.map((d) => {
                  const active = state.weekdays.includes(d.value);
                  return (
                    <button
                      key={d.value}
                      type="button"
                      aria-pressed={active}
                      onClick={() => toggleWeekday(d.value)}
                      className={`py-2 rounded-lg text-xs font-medium border transition-colors ${
                        active
                          ? 'bg-sky-500/20 border-sky-500/50 text-sky-300'
                          : 'bg-slate-900 border-slate-800 hover:bg-slate-800 text-slate-400'
                      }`}
                    >
                      {d.short}
                    </button>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() =>
                      updateState((prev) => ({
                        ...prev,
                        mode: 'weekly',
                        weekdays: [1, 2, 3, 4, 5],
                      }))
                    }
                    className={`px-2.5 py-1 rounded-md border transition-colors ${
                      weekdayKey === '1,2,3,4,5'
                        ? 'bg-sky-500/20 border-sky-500/50 text-sky-300'
                        : 'bg-slate-900 border-slate-800 hover:bg-slate-800 text-slate-300'
                    }`}
                  >
                    Weekdays
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      updateState((prev) => ({ ...prev, mode: 'weekly', weekdays: [0, 6] }))
                    }
                    className={`px-2.5 py-1 rounded-md border transition-colors ${
                      weekdayKey === '0,6'
                        ? 'bg-sky-500/20 border-sky-500/50 text-sky-300'
                        : 'bg-slate-900 border-slate-800 hover:bg-slate-800 text-slate-300'
                    }`}
                  >
                    Weekends
                  </button>
                </div>
                {renderTimePicker('weekly')}
              </div>
            </div>
          )}

          {state.mode === 'monthly' && (
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-2.5">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-slate-300 font-medium">Run on the</span>
                <select
                  value={state.dayOfMonth}
                  onChange={(e) =>
                    updateState((prev) => ({
                      ...prev,
                      mode: 'monthly',
                      dayOfMonth: Number(e.target.value),
                    }))
                  }
                  aria-label="Day of month"
                  className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 font-mono text-slate-100 focus:outline-none focus:border-sky-500"
                >
                  {MONTH_DAYS.map((d) => (
                    <option key={d} value={d}>
                      {formatOrdinal(d)}
                    </option>
                  ))}
                </select>
                <span className="text-slate-400">of every month</span>
                {renderTimePicker('monthly')}
              </div>
              {state.dayOfMonth > 28 && (
                <p className="text-[11px] text-amber-300/90">
                  Note: Months with fewer than {state.dayOfMonth} days will be skipped by standard
                  cron.
                </p>
              )}
            </div>
          )}

          {state.mode === 'custom' && (
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-2.5">
              <label className="block text-xs font-medium text-slate-300">
                5-field Cron Expression ({timezone})
              </label>
              <input
                value={state.customExpr}
                onChange={(e) =>
                  updateState((prev) => ({
                    ...prev,
                    mode: 'custom',
                    customExpr: e.target.value,
                  }))
                }
                placeholder="0 2 * * *"
                className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-sm font-mono text-slate-100 focus:outline-none focus:border-sky-500"
              />
              <div className="text-[11px] font-mono text-slate-500">
                Minute (0–59) · Hour (0–23) · Day (1–31) · Month (1–12) · Weekday (0–6, Sun=0)
              </div>
              <div className="flex flex-wrap gap-1.5 pt-0.5">
                {CUSTOM_PRESETS.map((p) => {
                  const active = state.customExpr.trim() === p.expr;
                  return (
                    <button
                      key={p.label}
                      type="button"
                      onClick={() =>
                        updateState((prev) => ({ ...prev, mode: 'custom', customExpr: p.expr }))
                      }
                      className={`px-2.5 py-1 rounded-md text-xs border transition-colors ${
                        active
                          ? 'bg-sky-500/20 border-sky-500/50 text-sky-300'
                          : 'bg-slate-900 border-slate-800 hover:bg-slate-800 text-slate-300'
                      }`}
                    >
                      {p.label}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="p-3.5 rounded-xl bg-slate-950 border border-slate-800 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-1.5 text-sky-400 font-medium min-w-0">
                <Clock className="w-3.5 h-3.5 shrink-0" />
                <span className="truncate">{describeCronSchedule(schedule)}</span>
                <span className="text-slate-500 font-normal shrink-0">({timezone})</span>
              </div>
              {schedule.trim() !== '' && state.mode !== 'custom' && (
                <button
                  type="button"
                  onClick={() => handleModeChange('custom')}
                  title="Edit raw cron expression"
                  className="px-2 py-0.5 rounded bg-slate-900 border border-slate-800 hover:border-sky-500/50 font-mono text-[11px] text-slate-400 hover:text-sky-300 transition-colors"
                >
                  {schedule.trim()}
                </button>
              )}
            </div>

            {cronError && (
              <div className="p-2 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
                {cronError}
              </div>
            )}

            {cronPreview.length > 0 && (
              <div className="pt-2 border-t border-slate-800/70 space-y-1.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-400">
                  <Calendar className="w-3.5 h-3.5 text-slate-500" />
                  Next 5 runs
                </div>
                <ul className="grid grid-cols-1 sm:grid-cols-2 gap-1 text-xs text-slate-300 font-mono">
                  {cronPreview.map((ts) => (
                    <li key={ts}>• {formatDateTime(ts)}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
