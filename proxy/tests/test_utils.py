import unittest

from src.utils import http_404_response


class UtilsTests(unittest.TestCase):
    def test_404_response_is_valid_http(self):
        response = http_404_response()
        headers, body = response.split(b"\r\n\r\n", 1)
        self.assertTrue(headers.startswith(b"HTTP/1.1 404 Error\r\n"))
        self.assertIn(b"Content-Length: 9", headers)
        self.assertEqual(body, b"404 Error")


if __name__ == "__main__":
    unittest.main()
