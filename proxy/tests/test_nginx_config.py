import unittest

from generate_nginx_conf import render_nginx_config


class NginxConfigTests(unittest.TestCase):
    def config(self, fail_open):
        return {
            "services": [
                {
                    "name": "service_one",
                    "target_ip": "service-one",
                    "target_port": 5001,
                    "listen_port": 5001,
                }
            ],
            "global_config": {
                "nginx": {
                    "connect_timeout": 3,
                    "max_fails": 1,
                    "fail_timeout": 20,
                    "fail_open": fail_open,
                }
            },
        }

    def test_fail_closed_has_no_direct_backend(self):
        rendered = render_nginx_config(self.config(False))
        self.assertIn("server proxy:5001", rendered)
        self.assertNotIn("service-one:5001", rendered)
        self.assertNotIn("backup", rendered)

    def test_fail_open_adds_direct_backend_as_backup(self):
        rendered = render_nginx_config(self.config(True))
        self.assertIn("server service-one:5001 backup;", rendered)


if __name__ == "__main__":
    unittest.main()
