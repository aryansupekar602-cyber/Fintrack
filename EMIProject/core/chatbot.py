import re
import requests
import os
import json
from django.db.models import Sum
from expenses.models import Expense
from .models import Saving, Investment, Loan, Policy
from datetime import date, timedelta

class ChatBotService:
    def __init__(self):
        # API Keys - prioritize environment variables for security
        self.gemini_key = os.environ.get("GOOGLE_API_KEY", "")
        self.openai_key = os.environ.get("OPENAI_API_KEY", "")
        self.anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "")

        # API URLs
        self.gemini_url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash-exp:generateContent?key={self.gemini_key}"
        self.openai_url = "https://api.openai.com/v1/chat/completions"
        self.anthropic_url = "https://api.anthropic.com/v1/messages"

        # Available providers
        self.providers = []
        if self.openai_key:
            self.providers.append("openai")
        if self.gemini_key:
            self.providers.append("gemini")
        if self.anthropic_key:
            self.providers.append("anthropic")

    def get_context_data(self, user=None):
        """Gather comprehensive financial context for the AI"""
        today = date.today()
        first_day_month = today.replace(day=1)
        first_day_year = today.replace(month=1, day=1)

        # Overall totals
        total_expenses = Expense.objects.aggregate(Sum('amount'))['amount__sum'] or 0
        total_savings = Saving.objects.aggregate(Sum('amount'))['amount__sum'] or 0
        total_investments = Investment.get_total_invested()
        total_insurance = Policy.get_total_sum_assured()

        # Monthly data
        monthly_expenses = Expense.objects.filter(date__gte=first_day_month).aggregate(Sum('amount'))['amount__sum'] or 0
        monthly_savings = Saving.objects.filter(date__gte=first_day_month).aggregate(Sum('amount'))['amount__sum'] or 0
        monthly_investments = Investment.objects.filter(date__gte=first_day_month).aggregate(Sum('amount'))['amount__sum'] or 0

        # Loan data
        loans = Loan.objects.all()
        active_loans = loans.count()
        total_loan_principal = sum(float(l.principal) for l in loans)
        total_monthly_emi = float(Loan.get_total_emi())

        # Recent transactions (last 30 days)
        thirty_days_ago = today - timedelta(days=30)
        recent_expenses = Expense.objects.filter(date__gte=thirty_days_ago).order_by('-date')[:5]
        recent_savings = Saving.objects.filter(date__gte=thirty_days_ago).order_by('-date')[:3]

        # Category breakdown
        expense_categories = {}
        for expense in Expense.objects.filter(date__gte=first_day_month):
            cat = expense.get_category_display()
            expense_categories[cat] = expense_categories.get(cat, 0) + float(expense.amount)

        return {
            "user_name": user.username if user else "User",
            "current_date": today.strftime("%Y-%m-%d"),
            "currency": "INR",

            # Overall financial snapshot
            "total_expenses": float(total_expenses),
            "total_savings": float(total_savings),
            "total_investments": float(total_investments),
            "total_insurance_coverage": float(total_insurance),
            "net_worth": float(total_savings + total_investments),

            # Monthly data
            "monthly_expenses": float(monthly_expenses),
            "monthly_savings": float(monthly_savings),
            "monthly_investments": float(monthly_investments),

            # Loan information
            "active_loans_count": active_loans,
            "total_debt_principal": total_loan_principal,
            "monthly_emi_outflow": total_monthly_emi,

            # Category breakdown
            "expense_categories": expense_categories,
            "top_expense_categories": sorted(expense_categories.items(), key=lambda x: x[1], reverse=True)[:3],

            # Recent activity
            "recent_expenses_count": recent_expenses.count(),
            "recent_savings_count": recent_savings.count(),

            # Financial ratios
            "savings_rate": (monthly_savings / monthly_expenses * 100) if monthly_expenses > 0 else 0,
            "investment_to_savings_ratio": (monthly_investments / monthly_savings * 100) if monthly_savings > 0 else 0,
        }

    def call_openai_api(self, user_message, context_data):
        if not self.openai_key:
            return None
            
        system_prompt = (
            f"You are FinBot, a helpful financial assistant. "
            f"Here is the user's current financial snapshot: {json.dumps(context_data)}. "
            f"Answer the user's question concisely based on this data."
        )
        
        headers = {
            "Authorization": f"Bearer {self.openai_key}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": "gpt-3.5-turbo",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message}
            ],
            "max_tokens": 150
        }
        
        try:
            response = requests.post(self.openai_url, headers=headers, json=payload, timeout=8)
            response.raise_for_status()
            return response.json()['choices'][0]['message']['content']
        except Exception as e:
            print(f"OpenAI API Error: {e}")
            return None

    def call_anthropic_api(self, user_message, context_data):
        """Call Anthropic Claude API"""
        if not self.anthropic_key:
            return None

        system_prompt = (
            f"You are FinBot, a helpful financial assistant for a FinTech dashboard. "
            f"Here is the user's current financial snapshot: {json.dumps(context_data)}. "
            f"Answer the user's question concisely based on this data. "
            f"If the question is not about finances, politely steer them back to financial topics."
        )

        headers = {
            "x-api-key": self.anthropic_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json"
        }

        payload = {
            "model": "claude-3-haiku-20240307",
            "max_tokens": 150,
            "system": system_prompt,
            "messages": [
                {"role": "user", "content": user_message}
            ]
        }

        try:
            response = requests.post(self.anthropic_url, headers=headers, json=payload, timeout=8)
            response.raise_for_status()
            data = response.json()
            return data['content'][0]['text']
        except Exception as e:
            print(f"Anthropic API Error: {e}")
            return None
        if not self.gemini_key:
            return None
        
        system_prompt = (
            f"You are FinBot, a helpful financial assistant for a FinTech dashboard. "
            f"Here is the user's current financial snapshot: {json.dumps(context_data)}. "
            f"Answer the user's question concisely based on this data. "
            f"If the question is not about finances, politely steer them back."
        )

        payload = {
            "contents": [{
                "parts": [{"text": system_prompt + "\n\nUser: " + user_message}]
            }]
        }

        try:
            response = requests.post(self.gemini_url, json=payload, timeout=5)
            response.raise_for_status()
            data = response.json()
            return data['candidates'][0]['content']['parts'][0]['text']
        except Exception as e:
            print(f"Gemini API Error: {e}")
            return None

    def process_message(self, user, message):
        """
        Process the user's message. Tries available APIs in order, then Rule-Based fallback.
        """
        message_lower = message.lower().strip()
        context = self.get_context_data(user)

        # 1. Try OpenAI (most reliable)
        if "openai" in self.providers:
            openai_response = self.call_openai_api(message, context)
            if openai_response:
                return openai_response

        # 2. Try Anthropic Claude (good alternative)
        if "anthropic" in self.providers:
            anthropic_response = self.call_anthropic_api(message, context)
            if anthropic_response:
                return anthropic_response

        # 3. Try Gemini (Google's API)
        if "gemini" in self.providers:
            gemini_response = self.call_gemini_api(message, context)
            if gemini_response:
                return gemini_response

        # 4. Fallback: Enhanced Rule-Based Logic
        return self.fallback_responses(user, message_lower, context)

    def fallback_responses(self, user, message_lower, context):
        """Enhanced rule-based responses when AI APIs are unavailable"""
        # Greetings
        if any(word in message_lower for word in ['hello', 'hi', 'hey', 'greetings']):
            return f"Hello {user.username.title()}! I am FinBot (Running in Local Mode). I can track your expenses, savings, and net worth."

        # Help
        if 'help' in message_lower or 'what can you do' in message_lower:
            return "I can track your finances. Try asking:\n- 'Total expenses'\n- 'How much have I saved?'\n- 'Show my investments'\n- 'What is my net worth?'"

        # Expenses
        if 'expense' in message_lower or 'spent' in message_lower or 'spending' in message_lower:
            return f"Your total recorded expenses amount to ₹{context['expenses']:,.2f}."

        # Savings
        if 'save' in message_lower or 'saving' in message_lower:
            return f"You have currently saved a total of ₹{context['savings']:,.2f}. Great job!"

        # Investments
        if 'invest' in message_lower:
            return f"Your total investment portfolio is valued at ₹{context['investments']:,.2f}."

        # Policies / Insurance
        if 'policy' in message_lower or 'insurance' in message_lower:
            return f"Your total insurance sum assured is ₹{context['insurance_coverage']:,.2f}."

        # Loans / EMI
        if 'loan' in message_lower or 'emi' in message_lower or 'debt' in message_lower:
            return f"You have {context['active_loans_count']} active loans. Your total monthly EMI obligation is ₹{context['monthly_emi_outflow']:,.2f}."

        # Net Worth
        if 'net worth' in message_lower or 'wealth' in message_lower:
            return f"Your approximate liquid net worth (Savings + Investments) is ₹{context['net_worth']:,.2f}."

        # Default fallback
        return "I'm running in local mode. Please configure OPENAI_API_KEY or GOOGLE_API_KEY for full AI capabilities."
