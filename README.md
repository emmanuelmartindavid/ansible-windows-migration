# Ansible - Pipeline de Migracion Windows Server

> Orquestacion automatizada de la migracion de 500+ servidores remotos desde Windows Server 2008 hacia Hyper-V / Windows Server 2019, mediante playbooks de Ansible y CI/CD con GitHub Actions.

## Arquitectura general

```
[Nodo de control / GitHub Actions] ---VPN---> [Red corporativa]
                                                     |
      +------------------------------------------------------+
      |       500+ sucursales alcanzables por IP             |
      +------------------------------------------------------+
                     |
    ansible-playbook migrate_sucursales.yml -l S001
                     |
          +----------v-----------+
          |      ETAPA 1         |  [servidor_fisico]
          |  paso_1_backup.ps1   |  Backup de datos -> E:\backup
          |                      |  Apagar VM legacy (WS2008)
          |                      |  Encender VM nueva (Hyper-V / WS2019)
          +----------+-----------+
                     |
          +----------v-----------+
          |      ETAPA 2         |  [smf02_nuevo]
          | paso_2_migracion_db  |  Migrar bases de datos
          |       .ps1           |  Importar configuracion DHCP
          +----------+-----------+
                     |
          +----------v-----------+
          |      ETAPA 3         |  [servidor_fisico]
          | paso_3_asignacion_Ip |  Reasignar IP por DNS -> VM nueva
          |       .ps1           |  Apagar VM legacy definitivamente
          +----------+-----------+
                     |
          +----------v-----------+
          |      ETAPA 4         |  [smf02_nuevo]
          |  paso_4_apps.ps1     |  Migrar aplicaciones WS2008 -> WS2019
          +----------+-----------+
                     |
          +----------v-----------+
          |      ETAPA 5         |  [servidor_fisico]
          | paso_5_eliminacion_  |  Eliminar VM legacy
          | finalizacion.ps1     |  Reiniciar VM nueva para validacion
          +----------+-----------+
                     |
          [Sucursal migrada a WS2019]
```

## Ejecucion manual

```bash
# Migrar una sucursal
ansible-playbook migrate_sucursales.yml -i inventory.yml -l S001 --ask-vault-pass

# Reanudar desde una etapa especifica (si falla en etapa 3)
ansible-playbook migrate_sucursales.yml -i inventory.yml -l S001 --tags etapa3,etapa4,etapa5 --ask-vault-pass

# Migrar una region completa (de a 1 sucursal por vez)
ansible-playbook migrate_sucursales.yml -i inventory.yml -l region_caba --serial 1

# Verificar sintaxis
ansible-playbook migrate_sucursales.yml -i inventory.yml --syntax-check

# Verificar conectividad
ansible servidor_fisico,smf02_nuevo -i inventory.yml -l S001 -m win_ping --ask-vault-pass
```

## Pipeline CI/CD (GitHub Actions)

```
Pipeline de GitHub Actions:

  1. Validate     -> ansible-lint, syntax-check (automatico)
  2. Pre-check    -> win_ping a servidor_fisico y smf02_nuevo (automatico)
  3. Approval     -> Puerta de aprobacion manual en GitHub
  4. Migrate      -> ansible-playbook -l S001 (5 etapas)
  5. Notify       -> Notificacion por email/Teams con el resultado
```

### Uso

1. Ir a **GitHub → Actions → Branch Migration**
2. Click **Run workflow**
3. Ingresar codigo de sucursal (ej: `S001`)
4. Seleccionar etapa de inicio (default: `1`, para reanudar tras un fallo)
5. Esperar aprobacion manual en el environment `production`
6. Recibir notificacion con el resultado

### Setup del runner

```bash
# En un servidor dentro de la red corporativa
mkdir actions-runner && cd actions-runner
curl -o actions-runner-linux-x64-2.311.0.tar.gz -L \
  https://github.com/actions/runner/releases/download/v2.311.0/actions-runner-linux-x64-2.311.0.tar.gz
tar xzf actions-runner-linux-x64-2.311.0.tar.gz
./config.sh --url https://github.com/TU_ORG/ansible-windows-migration --token TOKEN
./svc.sh install
./svc.sh start
```

### Secrets en GitHub

| Secret | Descripcion |
|--------|-------------|
| `ANSIBLE_VAULT_PASSWORD` | Password del vault para desencriptar credenciales |
| `TEAMS_WEBHOOK_URL` | URL del webhook de Microsoft Teams (opcional) |

### Environment

Crear un environment llamado `production` en **Settings → Environments** con **Required reviewers** habilitado para requerir aprobacion manual antes de cada migracion.

## Estructura del proyecto

```
ansible-migration/
├── .github/
│   └── workflows/
│       └── migrate.yml          # Pipeline CI/CD (GitHub Actions)
├── migrate_sucursales.yml       # Playbook principal (5 etapas con tags)
├── inventory.yml                # Inventario de sucursales (IPs por grupo)
├── ansible.cfg                  # Configuracion de Ansible
├── requirements.yml             # Colecciones Ansible necesarias
├── scripts/
│   └── notify.sh                # Script de notificacion post-migracion
├── group_vars/
│   ├── all.yml                  # Variables globales (rutas de scripts)
│   └── vault.yml                # Credenciales (encryptar con ansible-vault)
└── README.md
```

## Scripts requeridos en los servidores

Los siguientes `.ps1` deben estar deployados en `C:\Migracion\` de cada servidor:

| Script | Host destino | Descripcion |
|--------|-------------|-------------|
| `paso_1_backup.ps1` | servidor_fisico | Backup de datos, apagar VM legacy, encender VM nueva |
| `paso_2_migracion_db.ps1` | smf02_nuevo | Migracion de base de datos y DHCP |
| `paso_3_asignacion_Ip.ps1` | servidor_fisico | Reasignacion de IP por DNS |
| `paso_4_apps.ps1` | smf02_nuevo | Migracion de aplicaciones |
| `paso_5_eliminacion_finalizacion.ps1` | servidor_fisico | Eliminar VM legacy, reiniciar VM nueva |

## Agregar sucursales

Editar `inventory.yml` y agregar un grupo con el codigo de sucursal:

```yaml
S999:
  hosts:
    servidor_fisico:
      ansible_host: 10.0.99.10
      sucursal_nombre: "Nueva Sucursal"
    smf02_nuevo:
      ansible_host: 10.0.99.20
```

## Setup inicial

```bash
# 1. Instalar dependencias
pip install pywinrm
ansible-galaxy collection install -r requirements.yml

# 2. Encryptar credenciales
ansible-vault encrypt group_vars/vault.yml

# 3. Configurar vault password file para CI/CD
echo "TU_PASSWORD" > .vault-pass
echo ".vault-pass" >> .gitignore

# 4. Verificar conectividad
ansible all -i inventory.yml -m win_ping --ask-vault-pass
```

## Requisitos previos

- Ansible 2.12+
- pywinrm (`pip install pywinrm`)
- WinRM habilitado en todos los servidores Windows
- Scripts `.ps1` de migracion deployados en `C:\Migracion\`
- Conexion VPN o acceso directo a la red de los servidores
- GitHub Actions self-hosted runner en la red corporativa (para CI/CD)
