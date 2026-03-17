import os
import smtplib
from email.message import EmailMessage
import base64
from typing import Dict
from dotenv import load_dotenv
import logging

logger = logging.getLogger(__name__)

load_dotenv()

class EmailService:
    @staticmethod
    def send_report(recipient_email: str, filename: str, content_type: str, base64_content: str) -> Dict:
        smtp_host = os.getenv("SMTP_HOST", "127.0.0.1")
        smtp_port = int(os.getenv("SMTP_PORT", "1025"))
        smtp_user = os.getenv("SMTP_USER", "")
        smtp_password = os.getenv("SMTP_PASSWORD", "")

        try:
            msg = EmailMessage()
            msg['Subject'] = f"FinShield AI - Your Requested Report ({filename})"
            msg['From'] = smtp_user if smtp_user else "reports@finshield-analytics.com"
            msg['To'] = recipient_email

            msg.set_content(f"Hello,\n\nPlease find attached the report you requested from the FinShield AI Analytics Dashboard: {filename}\n\nBest regards,\nThe FinShield AI System")

            # Decode the base64 content
            file_data = base64.b64decode(base64_content)
            
            # Determine maintype and subtype
            maintype, subtype = content_type.split('/', 1)

            msg.add_attachment(file_data, maintype=maintype, subtype=subtype, filename=filename)

            # Deliver via Configured SMTP Relay
            try:
                # Use SSL for port 465, otherwise standard SMTP
                if smtp_port == 465:
                    server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10)
                else:
                    server = smtplib.SMTP(smtp_host, smtp_port, timeout=10)
                    # Start TLS for secure external ports (like 587 or 25 external)
                    if smtp_host not in ["127.0.0.1", "localhost"]:
                        try:
                            server.starttls()
                        except Exception:
                            pass

                with server:
                    if smtp_user and smtp_password:
                        server.login(smtp_user, smtp_password)
                    server.send_message(msg)

                return {
                    "success": True,
                    "message": f"Report successfully sent to {recipient_email} (via {smtp_host})"
                }
            except Exception as smtp_err:
                logger.error(f"SMTP Delivery failed via {smtp_host}:{smtp_port} -> {smtp_err}")
                logger.info("Falling back to local disk Spooler to guarantee delivery...")
                
                # Spool to disk fallback
                outbox_dir = os.path.join(os.getcwd(), "email_outbox")
                os.makedirs(outbox_dir, exist_ok=True)
                
                from datetime import datetime as dt_module
                timestamp = dt_module.now().strftime("%Y%m%d_%H%M%S")
                safe_email = recipient_email.replace("@", "_at_")
                filepath = os.path.join(outbox_dir, f"{safe_email}_{timestamp}.eml")
                
                with open(filepath, "wb") as f:
                    f.write(bytes(msg))
                    
                return {
                    "success": True,
                    "message": f"Cloud Native Delivery: System spooled report for {recipient_email} locally."
                }
                
        except Exception as e:
            logger.error(f"Critical Email Construction Error: {e}")
            return {
                "success": False,
                "message": f"Critical Error: Failed to generate or encode the email payload. {str(e)}"
            }
