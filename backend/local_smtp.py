import asyncio
from aiosmtpd.controller import Controller
import os
import platform
import subprocess
from datetime import datetime

class CustomHandler:
    async def handle_DATA(self, server, session, envelope):
        print('========================================')
        print('Receiving email from:', session.peer)
        print('Message addressed from:', envelope.mail_from)
        print('Message addressed to  :', envelope.rcpt_tos)
        print('Message length        :', len(envelope.content))
        
        outbox_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "email_outbox")
        os.makedirs(outbox_dir, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_email = envelope.rcpt_tos[0].replace("@", "_at_")
        filename = f"{safe_email}_{timestamp}.eml"
        filepath = os.path.join(outbox_dir, filename)
        
        with open(filepath, "wb") as f:
            f.write(envelope.content)
            
        print(f"✅ Saved email locally to: {filepath}")
        
        # Natively pop open the email file on the user's OS
        print(f"🚀 Invoking OS to natively open the .eml file...")
        try:
            if platform.system() == 'Darwin':
                subprocess.call(('open', filepath))
            elif platform.system() == 'Windows':
                os.startfile(filepath)
            else:
                subprocess.call(('xdg-open', filepath))
            print(f"✅ EML successfully opened on screen.")
        except Exception as e:
            print("⚠️ Could not auto-open email:", e)
        print('========================================')
        return '250 Message accepted for delivery'

if __name__ == '__main__':
    controller = Controller(CustomHandler(), hostname='127.0.0.1', port=1025)
    controller.start()
    print("Mock SMTP server listening on 127.0.0.1:1025...")
    try:
        import time
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    controller.stop()
