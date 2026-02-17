import os
import django
import logging

# --- DJANGO SETUP (For Standalone Execution) ---
# This allows you to run "python fix_transactions.py" directly without "manage.py shell"
# We assume your project name is 'textile_pos' based on your file structure.
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'textile_pos.settings')
django.setup()

# --- IMPORTS (Must come after django.setup) ---
from django.db import transaction as db_transaction
from django.utils import timezone
from sales.models import Order
from financial.models import Transaction, Account, DailyShift

# Setup logging
logger = logging.getLogger(__name__)

def fix_current_shift_transactions():
    print("Starting repair process for OPEN SHIFTS ONLY...")
    
    # 1. Find currently open shifts (Active shifts only)
    open_shifts = DailyShift.objects.filter(is_closed=False)
    
    if not open_shifts.exists():
        print("No open shifts found to repair.")
        return

    total_fixed = 0
    total_deleted = 0

    for shift in open_shifts:
        print(f"Checking Shift #{shift.id} - Employee: {shift.employee} - Started: {shift.start_time}")
        
        # 2. Find orders specifically for this shift context
        #    - Created by the shift employee
        #    - Created after the shift started
        #    - Matches the 'no split payment' criteria (the bug trigger)
        orders = Order.objects.filter(
            user=shift.employee,
            created_at__gte=shift.start_time,
            cash_paid=0, 
            wallet_paid=0, 
            instapay_paid=0
        )
        
        print(f" -> Found {orders.count()} potential orders in this shift.")
        
        for order in orders:
            # Check if Received != Total (The condition where bug manifests as incorrect transaction)
            if order.received_amount != order.total_amount:
                
                # Find the transaction
                # We also ensure it belongs to the current shift to be safe
                tr = Transaction.objects.filter(
                    description__contains=f"#{order.id}",
                    transaction_type='SALE',
                    shift=shift 
                ).first()
                
                if tr:
                    # Logic to verify error: 
                    # The Transaction Amount equals Total Cost (300), 
                    # but it SHOULD equal Received Amount (0 or 100)
                    if tr.amount == order.total_amount and tr.amount != order.received_amount:
                        
                        print(f"    [FIXING] Order #{order.id}: Cost {order.total_amount} | Paid {order.received_amount} | Trans recorded as {tr.amount}")
                        
                        with db_transaction.atomic():
                            diff = tr.amount - order.received_amount
                            account = tr.account
                            
                            # 1. Fix Account Balance (Remove the extra money from the drawer balance)
                            account.balance -= diff
                            account.save()
                            
                            # 2. Fix Transaction Record
                            if order.received_amount == 0:
                                # If paid 0, remove transaction completely
                                tr.delete()
                                total_deleted += 1
                                print(f"      -> Transaction deleted (Unpaid Order)")
                            else:
                                # If partial payment, update amount
                                tr.amount = order.received_amount
                                tr.save()
                                total_fixed += 1
                                print(f"      -> Transaction updated to {order.received_amount}")

    print("-" * 30)
    print(f"Repair Complete.")
    print(f"Total Transactions Updated: {total_fixed}")
    print(f"Total Transactions Deleted: {total_deleted}")

if __name__ == "__main__":
    fix_current_shift_transactions()