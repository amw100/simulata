"""CLI for managing, running, and tracking DDS simulations."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from simulata.config import SimulationConfig
from simulata.db.store import Store
from simulata.engine.runner import RunResult, RunStatus, SimulationRunner

console = Console()


def _get_store(db_path: str | None = None) -> Store:
    return Store(db_path)


# ── Top-level group ──────────────────────────────────────────────────────────


@click.group()
@click.option("--db", default=None, help="Path to SQLite database file.")
@click.pass_context
def cli(ctx: click.Context, db: str | None) -> None:
    """Simulata – DDS interface simulation and testing framework."""
    ctx.ensure_object(dict)
    ctx.obj["db"] = db


# ── sim: manage simulation configs ───────────────────────────────────────────


@cli.group()
def sim() -> None:
    """Manage simulation configurations."""


@sim.command("register")
@click.argument("config_path", type=click.Path(exists=True))
@click.option("--name", default=None, help="Override simulation name.")
@click.pass_context
def sim_register(ctx: click.Context, config_path: str, name: str | None) -> None:
    """Register a simulation configuration file."""
    config = SimulationConfig.from_yaml(config_path)
    sim_name = name or config.name
    store = _get_store(ctx.obj["db"])
    store.register_simulation(
        sim_name, str(Path(config_path).resolve()), config.description
    )
    store.close()
    console.print(f"[green]Registered simulation:[/green] {sim_name}")


@sim.command("list")
@click.pass_context
def sim_list(ctx: click.Context) -> None:
    """List registered simulations."""
    store = _get_store(ctx.obj["db"])
    sims = store.list_simulations()
    store.close()

    if not sims:
        console.print("[dim]No simulations registered. Use 'simulata sim register' to add one.[/dim]")
        return

    table = Table(title="Registered Simulations")
    table.add_column("Name", style="cyan")
    table.add_column("Description")
    table.add_column("Config Path", style="dim")
    table.add_column("Created", style="dim")

    for s in sims:
        table.add_row(s.name, s.description, s.config_path, str(s.created_at))

    console.print(table)


@sim.command("remove")
@click.argument("name")
@click.pass_context
def sim_remove(ctx: click.Context, name: str) -> None:
    """Remove a registered simulation."""
    store = _get_store(ctx.obj["db"])
    if store.delete_simulation(name):
        console.print(f"[green]Removed:[/green] {name}")
    else:
        console.print(f"[red]Not found:[/red] {name}")
    store.close()


@sim.command("show")
@click.argument("config_path", type=click.Path(exists=True))
def sim_show(config_path: str) -> None:
    """Parse and display a simulation config file."""
    config = SimulationConfig.from_yaml(config_path)

    console.print(Panel(f"[bold]{config.name}[/bold]\n{config.description}", title="Simulation"))
    console.print(f"  Domain: {config.domain_id}  Timeout: {config.timeout_seconds}s")
    console.print(f"  Allow loss: {config.allow_message_loss}  Max loss: {config.max_acceptable_loss_percent}%\n")

    for t in config.topics:
        console.print(f"  [cyan]Topic:[/cyan] {t.name} (domain {t.domain_id})")
        console.print(f"    QoS: reliability={t.qos.reliability.value} durability={t.qos.durability.value}")
        if t.fields:
            fields_str = ", ".join(f"{f.name}:{f.type}" for f in t.fields)
            console.print(f"    Fields: {fields_str}")

    console.print()
    for p in config.participants:
        console.print(f"  [green]Participant:[/green] {p.name}")
        for w in p.writers:
            console.print(f"    [yellow]Writer[/yellow] -> {w.topic} ({w.message_count} msgs @ {w.send_interval_ms}ms)")
        for r in p.readers:
            console.print(f"    [blue]Reader[/blue] <- {r.topic}")


# ── run: execute simulations ─────────────────────────────────────────────────


@cli.command("run")
@click.argument("config_path", type=click.Path(exists=True))
@click.option("--name", default=None, help="Override simulation name for this run.")
@click.option("--timeout", type=float, default=None, help="Override timeout in seconds.")
@click.option("--no-store", is_flag=True, help="Don't persist results to database.")
@click.option("--verbose", "-v", is_flag=True, help="Show all events during execution.")
@click.option("--json-output", is_flag=True, help="Output results as JSON.")
@click.pass_context
def run_simulation(
    ctx: click.Context,
    config_path: str,
    name: str | None,
    timeout: float | None,
    no_store: bool,
    verbose: bool,
    json_output: bool,
) -> None:
    """Run a simulation from a config file."""
    config = SimulationConfig.from_yaml(config_path)
    if name:
        config.name = name
    if timeout:
        config.timeout_seconds = timeout

    runner = SimulationRunner(config)

    if verbose:
        runner.tracker.on_event(lambda e: console.print(
            f"  [{e.severity.value}] {e.category.value}: {e.message}"
        ))

    if not json_output:
        console.print(f"\n[bold]Running simulation:[/bold] {config.name}")
        console.print(f"  Participants: {len(config.participants)}  "
                       f"Topics: {len(config.topics)}  "
                       f"Timeout: {config.timeout_seconds}s\n")

    result = asyncio.run(runner.run())

    if json_output:
        click.echo(json.dumps(result.to_dict(), indent=2))
    else:
        _print_result(result)

    # Persist
    if not no_store:
        store = _get_store(ctx.obj["db"])
        run_id = store.save_run(result)
        store.close()
        if not json_output:
            console.print(f"\n[dim]Run saved as ID {run_id}[/dim]")

    sys.exit(0 if result.passed else 1)


def _print_result(result: RunResult) -> None:
    """Pretty-print a run result."""
    status_colors = {
        RunStatus.PASSED: "green",
        RunStatus.FAILED: "red",
        RunStatus.ERROR: "red",
        RunStatus.TIMEOUT: "yellow",
    }
    color = status_colors.get(result.status, "white")

    console.print(Panel(
        f"[bold {color}]{result.status.value.upper()}[/bold {color}]",
        title=f"Result: {result.simulation_name}",
        subtitle=f"{result.duration_seconds:.3f}s",
    ))

    # Topic stats
    topic_stats = result.tracker.get_all_topic_stats()
    if topic_stats:
        table = Table(title="Message Statistics")
        table.add_column("Topic", style="cyan")
        table.add_column("Sent", justify="right")
        table.add_column("Received", justify="right")
        table.add_column("Lost", justify="right")
        table.add_column("Loss %", justify="right")

        for topic, stats in topic_stats.items():
            if topic == "__global__":
                continue
            loss_style = "red" if stats.loss_percent > 0 else "green"
            table.add_row(
                topic,
                str(stats.sent),
                str(stats.received),
                str(stats.lost),
                f"[{loss_style}]{stats.loss_percent:.1f}%[/{loss_style}]",
            )
        console.print(table)

    # Matching events
    matched = result.tracker.get_subscription_matched_events()
    if matched:
        console.print(f"\n[green]Subscription/Publication matched events: {len(matched)}[/green]")
        for e in matched[:10]:
            console.print(f"  {e.message}")
        if len(matched) > 10:
            console.print(f"  ... and {len(matched) - 10} more")

    # Incompatible QoS
    incompat = result.tracker.get_incompatible_qos_events()
    if incompat:
        console.print(f"\n[red]Incompatible QoS events: {len(incompat)}[/red]")
        for e in incompat:
            console.print(f"  {e.message}")

    # Errors
    if result.errors:
        console.print(f"\n[red]Errors ({len(result.errors)}):[/red]")
        for err in result.errors:
            console.print(f"  {err}")


# ── history: view past runs ──────────────────────────────────────────────────


@cli.group()
def history() -> None:
    """View past simulation runs and results."""


@history.command("list")
@click.option("--sim", "sim_name", default=None, help="Filter by simulation name.")
@click.option("--status", default=None, help="Filter by status (passed/failed/error/timeout).")
@click.option("--limit", default=20, help="Max number of runs to show.")
@click.pass_context
def history_list(ctx: click.Context, sim_name: str | None, status: str | None, limit: int) -> None:
    """List past simulation runs."""
    store = _get_store(ctx.obj["db"])
    runs = store.list_runs(simulation_name=sim_name, status=status, limit=limit)
    store.close()

    if not runs:
        console.print("[dim]No runs found.[/dim]")
        return

    table = Table(title="Simulation Runs")
    table.add_column("ID", justify="right", style="dim")
    table.add_column("Simulation", style="cyan")
    table.add_column("Status")
    table.add_column("Duration", justify="right")
    table.add_column("Events", justify="right")
    table.add_column("Errors", justify="right")
    table.add_column("Started", style="dim")

    status_colors = {"passed": "green", "failed": "red", "error": "red", "timeout": "yellow"}

    for r in runs:
        color = status_colors.get(r.status, "white")
        table.add_row(
            str(r.id),
            r.simulation_name,
            f"[{color}]{r.status}[/{color}]",
            f"{r.duration_seconds:.3f}s",
            str(r.total_events),
            str(r.error_count),
            r.started_at[:19],
        )

    console.print(table)


@history.command("show")
@click.argument("run_id", type=int)
@click.option("--events", is_flag=True, help="Show full event log.")
@click.option("--category", default=None, help="Filter events by category.")
@click.option("--severity", default=None, help="Filter events by minimum severity.")
@click.option("--topic", default=None, help="Filter events by topic.")
@click.option("--json-output", is_flag=True, help="Output as JSON.")
@click.pass_context
def history_show(
    ctx: click.Context,
    run_id: int,
    events: bool,
    category: str | None,
    severity: str | None,
    topic: str | None,
    json_output: bool,
) -> None:
    """Show details of a specific run."""
    store = _get_store(ctx.obj["db"])
    run = store.get_run(run_id)

    if not run:
        console.print(f"[red]Run {run_id} not found.[/red]")
        store.close()
        return

    if json_output:
        data = {
            "id": run.id,
            "simulation_name": run.simulation_name,
            "status": run.status,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "duration_seconds": run.duration_seconds,
            "total_events": run.total_events,
            "error_count": run.error_count,
            "errors": json.loads(run.errors_json),
            "summary": json.loads(run.summary_json),
            "message_summary": json.loads(run.message_summary_json),
        }
        if events:
            data["events"] = store.get_run_events(
                run_id, category=category, severity=severity, topic=topic
            )
        click.echo(json.dumps(data, indent=2))
        store.close()
        return

    status_colors = {"passed": "green", "failed": "red", "error": "red", "timeout": "yellow"}
    color = status_colors.get(run.status, "white")

    console.print(Panel(
        f"[bold {color}]{run.status.upper()}[/bold {color}]",
        title=f"Run #{run.id}: {run.simulation_name}",
        subtitle=f"{run.duration_seconds:.3f}s",
    ))

    console.print(f"  Started:  {run.started_at}")
    console.print(f"  Finished: {run.finished_at}")
    console.print(f"  Events:   {run.total_events}")
    console.print(f"  Errors:   {run.error_count}")

    # Message summary
    msg_summary = json.loads(run.message_summary_json)
    if msg_summary:
        table = Table(title="\nMessage Statistics")
        table.add_column("Topic", style="cyan")
        table.add_column("Sent", justify="right")
        table.add_column("Received", justify="right")
        table.add_column("Lost", justify="right")
        table.add_column("Loss %", justify="right")

        for topic, stats in msg_summary.items():
            loss = stats.get("loss_percent", 0)
            loss_style = "red" if loss > 0 else "green"
            table.add_row(
                topic,
                str(stats.get("sent", 0)),
                str(stats.get("received", 0)),
                str(stats.get("lost", 0)),
                f"[{loss_style}]{loss:.1f}%[/{loss_style}]",
            )
        console.print(table)

    # Errors
    run_errors = json.loads(run.errors_json)
    if run_errors:
        console.print(f"\n[red]Errors ({len(run_errors)}):[/red]")
        for err in run_errors:
            console.print(f"  {err}")

    # Event log
    if events:
        event_rows = store.get_run_events(
            run_id, category=category, severity=severity, topic=topic
        )
        if event_rows:
            console.print(f"\n[bold]Events ({len(event_rows)}):[/bold]")
            evt_table = Table()
            evt_table.add_column("Time", style="dim", max_width=12)
            evt_table.add_column("Sev", max_width=8)
            evt_table.add_column("Category", style="cyan", max_width=28)
            evt_table.add_column("Topic", max_width=20)
            evt_table.add_column("Message")

            sev_colors = {"debug": "dim", "info": "blue", "warning": "yellow", "error": "red", "critical": "red bold"}
            for ev in event_rows:
                sev = ev.get("severity", "info")
                sc = sev_colors.get(sev, "white")
                ts = ev.get("timestamp", "")
                if len(ts) > 19:
                    ts = ts[11:23]  # Show HH:MM:SS.mmm
                evt_table.add_row(
                    ts,
                    f"[{sc}]{sev}[/{sc}]",
                    ev.get("category", ""),
                    ev.get("topic", "") or "",
                    ev.get("message", ""),
                )
            console.print(evt_table)

    store.close()


@history.command("stats")
@click.option("--sim", "sim_name", default=None, help="Filter by simulation name.")
@click.pass_context
def history_stats(ctx: click.Context, sim_name: str | None) -> None:
    """Show aggregate statistics across runs."""
    store = _get_store(ctx.obj["db"])
    stats = store.get_run_stats(sim_name)
    store.close()

    if not stats:
        console.print("[dim]No runs recorded yet.[/dim]")
        return

    total = sum(stats.values())
    passed = stats.get("passed", 0)
    failed = stats.get("failed", 0)
    errors = stats.get("error", 0)

    title = f"Stats: {sim_name}" if sim_name else "Overall Stats"
    console.print(Panel(
        f"Total runs: {total}\n"
        f"[green]Passed: {passed}[/green]  "
        f"[red]Failed: {failed}[/red]  "
        f"[red]Errors: {errors}[/red]  "
        f"Pass rate: {(passed/total*100):.1f}%" if total > 0 else "No runs",
        title=title,
    ))


# ── init: create a new simulation config ─────────────────────────────────────


@cli.command("init")
@click.argument("name")
@click.option("--output", "-o", default=None, help="Output file path.")
def init_config(name: str, output: str | None) -> None:
    """Generate a starter simulation config file."""
    output_path = output or f"simulations/{name}.yaml"
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    config = SimulationConfig(
        name=name,
        description=f"Simulation: {name}",
        topics=[
            {
                "name": "ExampleTopic",
                "domain_id": 0,
                "fields": [
                    {"name": "id", "type": "int32"},
                    {"name": "value", "type": "float64"},
                    {"name": "label", "type": "string"},
                ],
                "qos": {
                    "reliability": "reliable",
                    "durability": "volatile",
                    "history_kind": "keep_last",
                    "history_depth": 1,
                },
            }
        ],
        participants=[
            {
                "name": "publisher",
                "writers": [
                    {
                        "topic": "ExampleTopic",
                        "message_count": 100,
                        "send_interval_ms": 10,
                    }
                ],
            },
            {
                "name": "subscriber",
                "readers": [
                    {
                        "topic": "ExampleTopic",
                    }
                ],
            },
        ],
    )

    config.to_yaml(output_path)
    console.print(f"[green]Created:[/green] {output_path}")
    console.print("Edit the file, then run with: [cyan]simulata run {output_path}[/cyan]")


if __name__ == "__main__":
    cli()
