import json


CFG_PATH = "config/config.json"
NGINX_CONF_PATH = "/nginx.conf"

NGINX_CONFIG = """worker_processes auto;

events {{
    worker_connections 1024;
}}

stream {{
{}
}}
"""

SERVICE_CONFIG = """
    upstream {service_name} {{
        server proxy:{listen_port} fail_timeout={fail_timeout}s max_fails={max_fails};
{backup_server}
    }}
    server {{
        proxy_connect_timeout {connect_timeout}s;
        listen {listen_port};
        listen [::]:{listen_port};
        proxy_pass {service_name};
    }}
"""


def render_nginx_config(config):
    nginx = config["global_config"]["nginx"]
    fail_timeout = nginx.get("fail_timeout", 5)
    max_fails = nginx.get("max_fails", 5)
    connect_timeout = nginx.get("connect_timeout", 5)
    fail_open = nginx.get("fail_open", True)

    services_config = ""
    for service in config["services"]:
        backup_server = ""
        if fail_open:
            backup_server = "        server {}:{} backup;".format(
                service["target_ip"], service["target_port"]
            )
        services_config += SERVICE_CONFIG.format(
            service_name=service["name"] + "_upstream",
            listen_port=service["listen_port"],
            connect_timeout=connect_timeout,
            max_fails=max_fails,
            fail_timeout=fail_timeout,
            backup_server=backup_server,
        )
    return NGINX_CONFIG.format(services_config)


def main():
    with open(CFG_PATH, encoding="utf-8") as file:
        config = json.load(file)
    with open(NGINX_CONF_PATH, "w", encoding="utf-8") as file:
        file.write(render_nginx_config(config))


if __name__ == "__main__":
    main()
