# Project layout

Everything bcome reads lives in a `bcome/` directory at the project root:

```text
my-project/
├── bcome/
│   ├── networks.yml        required: environments and clusters
│   ├── bcome-eks.yml       optional: settings
│   ├── bcome.yml           optional: settings, used only when bcome-eks.yml is absent
│   ├── k8_hierarchy.yml    optional: named views
│   └── plugins/            optional: your commands
│       ├── store.py       a plugin: loaded at startup
│       └── _shared.py      a helper: not loaded, importable by plugins
└── docs/bcome/             this guide (bcome guide)
```

| File | Read when | Page |
|---|---|---|
| `networks.yml` | always; bcome refuses to start without it | [networks.yml](03-networks.md) |
| `bcome-eks.yml` | at startup, if present | [Settings](04-settings.md) |
| `bcome.yml` | at startup, only if `bcome-eks.yml` is absent | [Settings](04-settings.md) |
| `k8_hierarchy.yml` | at startup, if present; its views appear as `view/NAME` in every namespace, and `default_view` is what `tree` draws for a namespace | [Views](07-views.md) |
| `plugins/*.py` | at startup, as code with your permissions (only run bcome in projects you trust); a broken plugin is reported and skipped | [Plugins](08-plugins.md) |

## Strict validation

Every file is checked when bcome starts. A typo is an error that names the file, the key and what was expected, instead of being silently ignored:

```text
✗ /path/to/my-project/bcome/networks.yml: 'prod' has unknown key 'regoin' (allowed: account_id, cluster_name, description, namespaces, profile, protected, region, type)
```

## Commit it

Commit the whole `bcome/` directory so everyone on the team sees the same environments, views and commands. It contains no secrets: authentication comes from each person's AWS SSO session.

## Sharing a project with other tools

Other tools may read the same `networks.yml`, `bcome.yml` and `k8_hierarchy.yml`, and reject keys they don't know. To share a project with one:

- keep `networks.yml` and `bcome.yml` to the keys both understand (no `protected:` or `namespaces:`)
- put bcome's settings in `bcome-eks.yml`, which only bcome reads
- bcome ignores other directories under `bcome/`, such as `orchestration/`; write commands in `plugins/`
