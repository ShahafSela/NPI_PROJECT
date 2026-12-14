import tkinter as tk
from tkinter import filedialog
from npi_orchestrator import run_gate_audit

def main():
    root = tk.Tk()
    root.withdraw()  # מסתיר את החלון הראשי הריק

    excel_path = filedialog.askopenfilename(
        title="Select NPI Project Excel File",
        filetypes=[("Excel files", "*.xlsx *.xls")]
    )

    if not excel_path:
        print("No file selected. Exiting.")
        return

    gate = input("Enter target gate (press Enter for default 'DDRR'): ").strip() or "DDRR"

    result = run_gate_audit(excel_path, gate_name=gate)
    print(f"\n================ FINAL GATER REPORT ================\n")
    print(result["gater_decision"])

if __name__ == "__main__":
    main()