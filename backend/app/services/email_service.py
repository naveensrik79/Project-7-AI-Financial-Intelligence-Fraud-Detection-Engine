import os
import smtplib
from email.message import EmailMessage
import base64
from typing import Dict
from dotenv import load_dotenv

load_dotenv()

class EmailService:
    @staticmethod
    def send_report(recipient_email: str, filename: str, content_type: str, base64_content: str) -> Dict:
        smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_user = os.getenv("SMTP_USER", "")
        smtp_password = os.getenv("SMTP_PASSWORD", "")

        try:
            msg = EmailMessage()
            msg['Subject'] = f"FinShield AI - Your Requested Report ({filename})"
            msg['From'] = smtp_user
            msg['To'] = recipient_email

            msg.set_content(f"Hello,\n\nPlease find attached the report you requested from the FinShield AI Analytics Dashboard: {filename}\n\nBest regards,\nThe FinShield AI System")

            # Decode the base64 content
            file_data = base64.b64decode(base64_content)
            
            # Determine maintype and subtype
            maintype, subtype = content_type.split('/', 1)

            msg.add_attachment(file_data, maintype=maintype, subtype=subtype, filename=filename)

            # Extract domain from recipient email
            domain = recipient_email.split('@')[-1]
            mx_record = None

            import dns.resolver
            try:
                # Ask the internet for the mail servers of the recipient's domain
                answers = dns.resolver.resolve(domain, 'MX')
                # Pick the highest priority (lowest preference value) MX server
                mx_record = sorted(answers, key=lambda r: r.preference)[0].exchange.to_text()
                print(f"Discovered MX Record for {domain}: {mx_record}")
            except Exception as dns_err:
                print(f"Could not resolve MX for {domain}: {dns_err}")

            # Try to connect directly to the destination MX server on port 25
            if mx_record:
                try:
                    with smtplib.SMTP(mx_record, 25, timeout=10) as server:
                        # Direct MX delivery shouldn't require auth since we are acting AS the MTA
                        # Many MTAs require starttls
                        try:
                            server.starttls()
                        except:
                            pass
                        server.send_message(msg)
                    return {
                        "success": True,
                        "message": f"Directly routed email to {mx_record} for delivery to {recipient_email}"
                    }
                except Exception as mx_err:
                    print(f"Direct MX Delivery blocked/failed ({mx_err}). Falling back to local SMTP relay...")
            
            # Fallback to local config 
            with smtplib.SMTP(smtp_host, smtp_port) as server:
                if smtp_host != "127.0.0.1" and smtp_host != "localhost":
                    server.starttls()
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)

            return {
                "success": True,
                "message": f"Report successfully sent to {recipient_email} (via {smtp_host})"
            }
        except Exception as e:
            print(f"SMTP Error: {e}")
            return {
                "success": False,
                "message": f"Failed to send email: {str(e)}"
            }
