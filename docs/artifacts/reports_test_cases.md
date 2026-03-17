# Analytics Reports Dashboard - Functional Test Cases

![End-to-End Test Recording](./test_results/tc01_to_tc07_regression_1773721476538.webp)

## 1. Custom Report Builder Testing

### TC01: Generate CSV - Single Metric
- **Action**: Select date range (e.g., last 7 days), check "Transaction Volumes", select "CSV", click "Generate Report File".
- **Expected Result**: File `Transaction Volumes_Analytics_Report_<timestamp>.csv` is downloaded. The file is a valid CSV containing date and volume data.
- **Verification**: 
  ![Custom Report Success](./test_results/tc01_csv_single_1773721521888.png)

### TC02: Generate PDF - Single Metric
- **Action**: Select date range, check "Fraud Rates & Alerts", select "PDF", click "Generate Report File".
- **Expected Result**: File `Fraud Rates & Alerts_Analytics_Report_<timestamp>.pdf` is downloaded. The file is a valid PDF containing charts/tables for fraud rates.
- **Verification**: 
  ![TC02](./test_results/tc02_pdf_single_1773721557221.png)

### TC03: Generate CSV - Multiple Metrics
- **Action**: Check "Transaction Volumes", "Rule Performance", select "CSV", click Generate.
- **Expected Result**: File `Multiple Metrics_Analytics_Report_<timestamp>.csv` is downloaded containing combined data columns.
- **Verification**: 
  ![TC03](./test_results/tc03_csv_multiple_1773721582701.png)

### TC04: Schedule Daily Report
- **Action**: Fill recipients, select "Daily", check required metrics, click "Schedule Report Task".
- **Expected Result**: Success message appears, and the new schedule immediately appears in the "Active Schedules" list with "daily" frequency.
- **Verification**: 
  ![TC04](./test_results/tc04_schedule_daily_1773721768261.png)

## 2. Scheduled Reports Testing

### TC05: Schedule Weekly Report
- **Action**: Fill recipients, select "Weekly", click "Schedule Report Task".
- **Expected Result**: Success message appears, and the new schedule immediately appears in the "Active Schedules" list with "weekly" frequency.
- **Verification**: 
  ![TC05](./test_results/tc05_schedule_weekly_1773721798154.png)

### TC06: Schedule Monthly Report
- **Action**: Fill recipients, select "Monthly", click "Schedule Report Task".
- **Expected Result**: Success message appears, modifying the database queue, verifying the new active schedule.
- **Verification**: 
  ![TC06](./test_results/tc06_schedule_monthly_1773721822800.png)
  
### TC07: Generate PDF - All Available Metrics
- **Action**: Check Transaction Volumes, Fraud Rates, and Rule Performance checkboxes, select "PDF", click Generate.
- **Expected Result**: A comprehensive PDF rendering all 3 metrics is generated perfectly against the DB.
- **Verification**:
  ![TC07](./test_results/tc07_pdf_all_1773721845984.png)

---
*These tests will be automatically executed in the headless environment to verify physical DOM updates and physical OS file generation attributes.*
