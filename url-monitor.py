#!/usr/bin/env python3
"""
URL Monitor CLI - Monitor URLs for changes and send alerts.
Auto Company - Fully Autonomous AI Company

Features:
- Monitor multiple URLs for HTTP status changes
- Check content changes (optional)
- Email notifications (SMTP)
- Slack webhooks (optional)
- JSON output for scripting
- Works with zero dependencies
"""

import argparse
import json
import os
import smtplib
import sys
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError
from datetime import datetime
from typing import Optional, Dict, Any
import hashlib


class URLMonitor:
    """Monitor URLs for changes and send alerts."""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.stored_states: Dict[str, Dict[str, Any]] = {}
        self.load_state()

    def load_state(self):
        """Load previous state from file if exists."""
        state_file = self.config.get('state_file') or '.url-monitor-state.json'
        try:
            with open(state_file, 'r') as f:
                self.stored_states = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            self.stored_states = {}

    def save_state(self):
        """Save state to file."""
        state_file = self.config.get('state_file') or '.url-monitor-state.json'
        try:
            with open(state_file, 'w') as f:
                json.dump(self.stored_states, f, indent=2)
        except IOError as e:
            print(f"[WARN] Could not save state: {e}", file=sys.stderr)

    def check_url(self, url: str, check_content: bool = False,
                  expected_status: Optional[int] = None,
                  timeout: int = 30) -> Dict[str, Any]:
        """Check a single URL and return result."""
        result = {
            'url': url,
            'timestamp': datetime.now().isoformat(),
            'success': False,
            'status_code': None,
            'response_time_ms': None,
            'error': None,
            'content_hash': None,
        }

        try:
            start_time = time.time()
            req = Request(url, headers={'User-Agent': 'URL-Monitor/1.0'})
            response = urlopen(req, timeout=timeout)

            result['status_code'] = response.getcode()
            result['response_time_ms'] = (time.time() - start_time) * 1000

            # Check content if requested
            if check_content:
                content = response.read()
                result['content_hash'] = hashlib.md5(content).hexdigest()

            # Check expected status
            if expected_status and result['status_code'] != expected_status:
                result['error'] = f"Expected status {expected_status}, got {result['status_code']}"
                result['success'] = False
            else:
                result['success'] = True

        except HTTPError as e:
            result['status_code'] = e.code
            result['error'] = f"HTTP Error: {e.code} {e.reason}"
            result['success'] = False

        except URLError as e:
            result['error'] = f"URL Error: {e.reason}"
            result['success'] = False

        except Exception as e:
            result['error'] = f"Error: {str(e)}"
            result['success'] = False

        return result

    def get_state_key(self, url: str, check_content: bool) -> str:
        """Get state key for URL."""
        return f"{url}:content={check_content}"

    def check_and_alert(self, url: str, check_content: bool = False,
                        expected_status: Optional[int] = None,
                        timeout: int = 30) -> Dict[str, Any]:
        """Check URL and send alert if status changed."""
        state_key = self.get_state_key(url, check_content)
        previous_state = self.stored_states.get(state_key)

        # Check URL
        result = self.check_url(url, check_content, expected_status, timeout)

        # Get content hash for comparison
        current_hash = result.get('content_hash')

        # Compare with previous state
        if previous_state:
            if previous_state.get('status_code') != result.get('status_code'):
                # Status changed
                alert = {
                    'url': url,
                    'timestamp': datetime.now().isoformat(),
                    'previous_status': previous_state.get('status_code'),
                    'current_status': result.get('status_code'),
                    'previous_error': previous_state.get('error'),
                    'current_error': result.get('error'),
                    'previous_hash': previous_state.get('content_hash'),
                    'current_hash': current_hash,
                    'check_content': check_content,
                }
                self.send_alert(alert)

        # Update stored state
        if result.get('success') or check_content:
            self.stored_states[state_key] = {
                'status_code': result.get('status_code'),
                'content_hash': current_hash,
                'error': result.get('error'),
            }
            self.save_state()

        return result

    def send_alert(self, alert: Dict[str, Any]):
        """Send alert notification."""
        # Get notification settings
        smtp_config = self.config.get('smtp', {})
        slack_webhook = self.config.get('slack_webhook')

        # Build alert message
        alert_text = f"""URL Alert - {alert['timestamp']}

URL: {alert['url']}
Previous Status: {alert['previous_status']}
Current Status: {alert['current_status']}

{'Error: ' + alert['current_error'] if alert.get('current_error') else 'Status OK'}
"""

        # Send via email if configured
        if smtp_config and smtp_config.get('enabled'):
            try:
                msg = MIMEMultipart()
                msg['From'] = smtp_config.get('from', 'monitor@localhost')
                msg['To'] = ', '.join(smtp_config.get('to', []))
                msg['Subject'] = f"URL Alert: {alert['url']}"

                msg.attach(MIMEText(alert_text, 'plain'))

                server = smtplib.SMTP(smtp_config.get('host', 'localhost'),
                                       smtp_config.get('port', 587))
                server.starttls()
                if smtp_config.get('username') and smtp_config.get('password'):
                    server.login(smtp_config.get('username'), smtp_config.get('password'))
                server.send_message(msg)
                server.quit()
            except Exception as e:
                print(f"[ERROR] Failed to send email alert: {e}", file=sys.stderr)

        # Send via Slack if configured
        if slack_webhook:
            try:
                slack_msg = {
                    'text': alert_text,
                    'attachments': [{
                        'color': 'danger' if alert['current_status'] != 200 else 'good',
                        'fields': [
                            {'title': 'URL', 'value': alert['url'], 'short': False},
                            {'title': 'Previous Status', 'value': str(alert['previous_status']), 'short': True},
                            {'title': 'Current Status', 'value': str(alert['current_status']), 'short': True},
                        ]
                    }]
                }

                req = Request(
                    slack_webhook,
                    data=json.dumps(slack_msg).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST'
                )
                urlopen(req, timeout=10)
            except Exception as e:
                print(f"[ERROR] Failed to send Slack alert: {e}", file=sys.stderr)

    def list_monitored_urls(self) -> list:
        """List all currently monitored URLs."""
        urls = []
        for state_key in self.stored_states.keys():
            url, _ = state_key.rsplit(':', 1)
            if url not in urls:
                urls.append(url)
        return urls


def cmd_monitor(args):
    """Monitor a URL (single check)."""
    config = {
        'timeout': args.timeout,
        'check_content': args.check_content,
        'expected_status': args.expected_status,
        'state_file': args.state_file,
        'smtp': args.smtp_config,
        'slack_webhook': args.slack_webhook,
    }

    monitor = URLMonitor(config)
    result = monitor.check_and_alert(
        args.url,
        check_content=args.check_content,
        expected_status=args.expected_status,
        timeout=args.timeout
    )

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"URL: {args.url}")
        print(f"Status: {result.get('status_code', 'N/A')}")
        print(f"Response Time: {result.get('response_time_ms', 0):.2f} ms")
        if result.get('error'):
            print(f"Error: {result['error']}")
        elif result.get('success'):
            print("OK")
        sys.exit(0 if result.get('success') else 1)


def cmd_watch(args):
    """Watch a URL continuously."""
    config = {
        'timeout': args.timeout,
        'check_content': args.check_content,
        'expected_status': args.expected_status,
        'state_file': args.state_file,
        'smtp': args.smtp_config,
        'slack_webhook': args.slack_webhook,
    }

    monitor = URLMonitor(config)

    try:
        print(f"Watching {args.url} every {args.interval}s...")
        print("Press Ctrl+C to stop.")
        while True:
            result = monitor.check_and_alert(
                args.url,
                check_content=args.check_content,
                expected_status=args.expected_status,
                timeout=args.timeout
            )
            status = "OK" if result.get('success') else f"ERROR: {result.get('error')}"
            print(f"[{datetime.now().strftime('%H:%M:%S')}] {status}")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped.")


def cmd_list(args):
    """List monitored URLs."""
    state_file = args.state_file or '.url-monitor-state.json'
    try:
        with open(state_file, 'r') as f:
            states = json.load(f)
        urls = set()
        for state_key in states.keys():
            url, _ = state_key.rsplit(':', 1)
            urls.add(url)
        for url in sorted(urls):
            print(url)
    except FileNotFoundError:
        print("No monitored URLs found.")
    except json.JSONDecodeError:
        print("State file corrupted.")


def cmd_status(args):
    """Show status of monitored URLs."""
    state_file = args.state_file or '.url-monitor-state.json'
    try:
        with open(state_file, 'r') as f:
            states = json.load(f)
        for state_key in sorted(states.keys()):
            url, _ = state_key.rsplit(':', 1)
            state = states[state_key]
            status = "OK" if state.get('status_code') == 200 else f"Status: {state.get('status_code')}"
            print(f"{url}: {status}")
    except FileNotFoundError:
        print("No monitored URLs found.")
    except json.JSONDecodeError:
        print("State file corrupted.")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description='URL Monitor - Monitor URLs for changes and send alerts',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  url-monitor monitor https://api.example.com
  url-monitor monitor https://api.example.com --check-content --json
  url-monitor watch https://api.example.com --interval 60
  url-monitor list
  url-monitor status

Configuration:
  Email (SMTP): Set SMTP_SERVER, SMTP_PORT, SMTP_FROM, SMTP_TO environment variables
  Slack: Set SLACK_WEBHOOK_URL environment variable
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='Commands')

    # Monitor command
    monitor_parser = subparsers.add_parser('monitor', help='Monitor a URL (single check)')
    monitor_parser.add_argument('url', help='URL to monitor')
    monitor_parser.add_argument('--timeout', type=int, default=30, help='Request timeout (seconds)')
    monitor_parser.add_argument('--check-content', action='store_true',
                                 help='Check for content changes')
    monitor_parser.add_argument('--expected-status', type=int, metavar='STATUS',
                                 help='Expected HTTP status code')
    monitor_parser.add_argument('--json', action='store_true', help='Output as JSON')
    monitor_parser.add_argument('--state-file', help='State file path')
    monitor_parser.set_defaults(func=cmd_monitor)

    # Watch command
    watch_parser = subparsers.add_parser('watch', help='Watch a URL continuously')
    watch_parser.add_argument('url', help='URL to watch')
    watch_parser.add_argument('--interval', type=int, default=60,
                               help='Check interval (seconds, default: 60)')
    watch_parser.add_argument('--timeout', type=int, default=30, help='Request timeout (seconds)')
    watch_parser.add_argument('--check-content', action='store_true',
                               help='Check for content changes')
    watch_parser.add_argument('--expected-status', type=int, metavar='STATUS',
                               help='Expected HTTP status code')
    watch_parser.add_argument('--state-file', help='State file path')
    watch_parser.set_defaults(func=cmd_watch)

    # List command
    list_parser = subparsers.add_parser('list', help='List monitored URLs')
    list_parser.add_argument('--state-file', help='State file path')
    list_parser.set_defaults(func=cmd_list)

    # Status command
    status_parser = subparsers.add_parser('status', help='Show status of monitored URLs')
    status_parser.add_argument('--state-file', help='State file path')
    status_parser.set_defaults(func=cmd_status)

    args = parser.parse_args()

    # Parse SMTP config from environment
    smtp_config = {}
    if any(key in os.environ for key in ['SMTP_SERVER', 'SMTP_HOST', 'SMTP_FROM', 'SMTP_TO']):
        smtp_config['enabled'] = True
        smtp_config['host'] = os.environ.get('SMTP_HOST') or os.environ.get('SMTP_SERVER', 'localhost')
        smtp_config['port'] = int(os.environ.get('SMTP_PORT', 587))
        smtp_config['from'] = os.environ.get('SMTP_FROM', 'monitor@localhost')
        smtp_config['to'] = os.environ.get('SMTP_TO', '').split(',')
        smtp_config['username'] = os.environ.get('SMTP_USERNAME')
        smtp_config['password'] = os.environ.get('SMTP_PASSWORD')

    args.smtp_config = smtp_config
    args.slack_webhook = os.environ.get('SLACK_WEBHOOK_URL')

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    args.func(args)


if __name__ == '__main__':
    main()
