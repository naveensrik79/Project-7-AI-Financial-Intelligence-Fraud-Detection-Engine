import sys
try:
    from app.services.email_service import EmailService
    EmailService.send_report('test@domain.com', 'test.pdf', 'application/pdf', 'JVBERi0xLjQKJcOkw7zDtsOfCjIgMCBvYmoKPDwvTGVuZ3RoIDMgMCBSL0ZpbHRlci9GbGF0ZURlY29kZT4+')
except Exception as e:
    print(repr(e))
    
