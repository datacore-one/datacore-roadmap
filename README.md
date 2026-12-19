# datacore-roadmap

Public Datacore 3.0 module for **Roadmap, Intent Graph, Sprint, and Project Canvas** management across any Datacore space (DIP-0022 v2).

## Capabilities

- **Roadmap (`roadmap.yaml`)**: `roadmap_summary`, `roadmap_validate`, `roadmap_drift`
- **Intent Graph (`org/intents.org`)**: `intent_graph`
- **Sprints (`sprints/<id>/sprint.yaml`)**: `sprint_status`, `sprint_sync` (dry-run by default)
- **Project Canvases (`CANVAS.md`, `sprints/*/canvas.md`, `org/projects.org`)**: `canvas_list`

## Installation

Install into any Datacore workspace under `.datacore/modules/roadmap`:

```bash
git clone https://github.com/datacore-one/datacore-roadmap.git .datacore/modules/roadmap
```

## Testing

```bash
pytest tests/
```

## License

MIT — see [LICENSE](LICENSE).
