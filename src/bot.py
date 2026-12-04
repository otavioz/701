"""
Main Telegram bot for receipt processing
"""
from functools import wraps
import logging
from datetime import datetime, timedelta, timezone
from telegram.constants import ParseMode

from telegram import MessageEntity, Update
from telegram.ext import (
    Application, CommandHandler, MessageHandler, 
    CallbackQueryHandler, ContextTypes, filters, Defaults
)
from src.exceptions import DuplicatedValue
from src.config import get_permitted_users, set_permitted_user
from handler.bill import BillReceiptBot
from handler.receipt import ReceiptBot

#https://core.telegram.org/bots/api#formatting-options

class AP701Bot:
    """Main Telegram bot for receipt processing"""
    
    def __init__(self, telegram_token: str, admin_chat_id: str = None):
        self.token = telegram_token
        self.admin_chat_id = admin_chat_id
        
        # Setup application
        defaults = Defaults(parse_mode=ParseMode.HTML, tzinfo=timezone(timedelta(hours=-3))) #tzinfo.timezone('America/Sao_Paulo'))
        #persistence = PicklePersistence(filepath="db/conversationbot")

        self.application = Application.builder().token(self.token).defaults(defaults).build()
                
        # Setup handlers
        self._setup_handlers()
        self.receipt = ReceiptBot()
        self.bill = BillReceiptBot(self.receipt.db)
        
        # Add error handler
        self.application.add_error_handler(self.error_handler)
        
        self.logger = logging.getLogger(__name__)
    
    def _setup_handlers(self):
        """Setup all bot handlers"""
        handlers = [
            CommandHandler("start", self._safe_handler(self.start_command)),
            CommandHandler("help", self._safe_handler(self.help_command)),
            CommandHandler("qr", self._safe_handler(self.read_qrcode)),
            CommandHandler("dcompras", self._safe_handler(self.download_products)),
            CommandHandler("drecibos", self._safe_handler(self.download_receipts)),
            CommandHandler("resumocompras", self._safe_handler(self.products_sumup)),
            CommandHandler("resumocontas", self._safe_handler(self.accounts_summary)),
            CommandHandler("bills", self._safe_handler(self.monthly_bills)),
            CommandHandler("fechamento", self._safe_handler(self.monthly_closing)),
            CommandHandler("add", self._safe_handler(self.add_user)),
            MessageHandler(filters.PHOTO, self._safe_handler(self.handle_photo)),
            #MessageHandler(filters.Document.IMAGE, self._safe_handler(self.handle_document_image)),
            CallbackQueryHandler(
                self._safe_handler(self.handle_product_click), 
                pattern="^(select_|deselect_|confirm_|cancel_|save_pix|adjust_pix)"),
            CallbackQueryHandler(
                self._safe_handler(self.handle_product_file), 
                pattern="^(clean_file|keep_)"),
            #MessageHandler(filters.Regex(r"pattern"),self._safe_handler(self.url)),
            MessageHandler(filters.Entity(MessageEntity.URL) | filters.Entity(MessageEntity.TEXT_LINK) ,self._safe_handler(self.url)),
            MessageHandler(filters.TEXT & ~filters.COMMAND, self.echo)
        ]
        
        for handler in handlers:
            self.application.add_handler(handler)
    def _safe_handler(self, handler_func):
        """Decorator to safely wrap handler functions"""
        async def wrapped_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
            try:
                user_id = update.effective_user.id
                permitted_users = get_permitted_users()
                if user_id not in permitted_users:
                    self.logger.warning("Unauthorized access denied for {}.".format(user_id))
                    return await update.message.reply_text("Usuário \<{}> não autorizado!".format(user_id), parse_mode='Markdown')
                self._log_user_interaction(update)
                return await handler_func(update, context)
            except Exception as e:
                self.logger.error(f"Handler error: {e}")
                await self.error_handler(update, context)
        
        return wrapped_handler
    
    #def restricted(func):
    #    @wraps(func)
    #    async def wrapped(self, update: Update, context: ContextTypes, *args, **kwargs):
    #        user_id = update.effective_user.id
    #        permitted_users = get_permitted_users()
    #        if user_id not in permitted_users:
    #            #print("Unauthorized access denied for {}.".format(user_id))
    #            self.logger.warning("Unauthorized access denied for {}.".format(user_id))
    #            await update.message.reply_text("Usuário não autorizado!", parse_mode='Markdown')
    #            return
    #        await func(self, update, context, *args, **kwargs)
    #        return
    #    return wrapped

    async def echo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.message.chat.type not in ['group', 'supergroup']:
            welcome_text = f"Não entendi! Digite /help para ver uma lista de funcionalidades do bot."
            await update.message.reply_text(welcome_text, parse_mode='Markdown')

    #@restricted
    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /start command"""
       
        welcome_text = f"""
        *Bot do 701*
        
        Utilize /help para mais informações!

        Criado por: Otávio V.
        """
        await update.message.reply_text(welcome_text, parse_mode='Markdown')

    #@restricted
    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Log the error and send a telegram message to notify the developer."""
        # Log the error before we do anything else, so we can see it even if something breaks.
        self.logger.error("Exception while handling an update:", exc_info=context.error)

        #tb_list = traceback.format_exception(None, context.error, context.error.__traceback__)
        #message = (f"Warning: \n{html.escape(tb_list[-1]).split(':')[-1]}")
        #chat_id = update.message.chat.id
        # Finally, send the message
         # Optionally, send a message to the user
        if update.effective_message:
            await update.effective_message.reply_text(
                "Opa! Algo deu errado! Contate o adminstrador."
            )
        #await context.bot.send_message(chat_id=chat_id, text=message, parse_mode=ParseMode.HTML)

    #@restricted
    async def products_sumup(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.receipt.products_sumup(update)

    #@restricted
    async def monthly_bills(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            if not context.args:
                messages = self.bill.monthly_summary()
            elif len(context.args) == 1:
                month_text, year_text = context.args[0].split("/")
                if len(month_text) != 2 or len(year_text) != 4:
                    raise ValueError("Informe mês e ano no formato MM/AAAA.")
                messages = self.bill.monthly_summary(
                    int(month_text), int(year_text)
                )
            else:
                raise ValueError("Informe apenas um argumento no formato MM/AAAA.")
        except ValueError as error:
            await update.effective_message.reply_text(
                f"Mês/ano inválido: {error}\n"
                "Uso: /bills [MM/AAAA] (exemplo: /bills 11/2026)"
            )
            return

        for message in messages:
            await update.effective_message.reply_text(message)

    async def accounts_summary(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        messages = self.bill.accounts_summary()
        for message in messages:
            await update.effective_message.reply_text(message)

    async def monthly_closing(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            if not context.args:
                today = datetime.now()
                reference_month, reference_year = today.month, today.year
            elif len(context.args) == 1:
                month_text, year_text = context.args[0].split("/")
                if len(month_text) != 2 or len(year_text) != 4:
                    raise ValueError("Informe o mês e o ano no formato MM/AAAA.")
                reference_month = int(month_text)
                reference_year = int(year_text)
            else:
                raise ValueError("Informe apenas um argumento no formato MM/AAAA.")
            messages = self.bill.close_month(reference_month, reference_year)
        except ValueError as error:
            await update.effective_message.reply_text(
                f"Mês/ano inválido: {error}\n"
                "Uso: /fechamento [MM/AAAA] (por exemplo, /fechamento 11/2026)"
            )
            return

        for message in messages:
            await update.effective_message.reply_text(message)

    #@restricted
    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle photo messages containing QR codes"""
        user_id = update.message.from_user.id
        try:
            await update.message.reply_text("🔍 Analisando imagem...")
            
            # Download photo
            #photo_file = await update.message.photo[-1].get_file()
            #with tempfile.NamedTemporaryFile(delete=False, suffix='.jpg') as temp_file:
            #    temp_path = temp_file.name
            #
            #await photo_file.download_to_drive(temp_path)
            await self.receipt.read_image(update) #,temp_path)
        except DuplicatedValue as e:
            self.logger.error(f"Transferência duplicada: {e}")
            await update.message.reply_text(f'A transação informada, de ID {e}, já foi inserida na base!')
        except FileNotFoundError as e:
            self.logger.error(f"Aquivo não encontrado: {e.filename}")
            await update.message.reply_text(f'Houve um erro na busca por autores válidos para solicitação, consulte um administrador.\n Arquivo {e.filename} ausente')
        except Exception as e:
            self.logger.error(f"Error processing photo: {e}")
            await update.message.reply_text("❌ Houve um erro durante o processamento da sua imagem, tente novamente.")
        #finally:
        #    # Cleanup
        #    if 'temp_path' in locals() and os.path.exists(temp_path):
        #        os.unlink(temp_path)

    #@restricted
    async def read_qrcode(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("Para começar é só enviar uma foto da nota fiscal com o QR  visível.\n"
        "Ao enviar uma foto irei:\n"
        "   1. 📱 Escanear o QR para encontrar as compras feitas através portal da Fazenda.\n"
        "   2. 📋 Extrair os items comprados.\n"
        "   4. ✅ E ai, *você* seleciona quais os items fazem parte das dispesas da casa.\n"
        "   5. 🛒 Os items são salvos automaticamente na planilha de gastos.", parse_mode='Markdown')

    #@restricted
    async def download_products(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.receipt.get_product_data(update)

    #@restricted
    async def download_receipts(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.receipt.get_receipts(update)


    #@restricted
    async def add_user(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.message.text.replace('/add','').strip()
        try:
            user_id = float(user_id)
            if not user_id:
                await update.message.reply_text("Para adicionar um usuário envie o texto _/add userid_", parse_mode='Markdown')
                return
            set_permitted_user(user_id)
            await update.message.reply_text("Usuário {} adicionado a lista de usuários permitidos!".format(user_id))
        except ValueError:
            await update.message.reply_text("Certifique-se se enviar o ID do usuário!\n _{}_ Não é um ID válido.".format(user_id))
        except FileNotFoundError:
            await update.message.reply_text("Não há lista de usuários com permissão para uso da aplicação.")

    #@restricted
    async def handle_product_click(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline keyboard button clicks"""
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        data = query.data
        try:
            await self.receipt.select_items(update, user_id, data)
        except DuplicatedValue as e:
            await update.callback_query.edit_message_text(f'Transação informada ({e}) já existe na base da dados.')
    
    #@restricted
    async def handle_product_file(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline keyboard button clicks"""
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        data = query.data
        await self.receipt.clean_file(update, user_id, data)

    #@restricted
    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /help command"""
        help_text = """
        🏳‍🌈 *Bot do 701* 🏢
                       
        *Funções:*
        /qr ou url: 
            Extrairei as compras feitas através do QRCode\.

        foto: 
            Identificarei se é um comprovante de PIX ou Comprovante Fiscal e farei a análise\.
        
        /dcompras:
            Retorna um _\.csv_ contendo todos as compras realizadas no mês por todos os moradores\.

        /drecibos:
            Retorna um _\.csv_ contendo todos as transferências realizadas no mês por todos os moradores\.
        
        /resumocompras:
            Lista todos os produtos do mês corrente e suas características\.

        /resumocontas:
            Lista as contas zeradas e as transações PIX do mês corrente\.

        /bills [MM\/AAAA]:
            Lista os produtos e PIX do mês informado; sem mês/ano, usa o mês atual\.

        /fechamento [MM\/AAAA]:
            Calcula o mês informado \(ou o mês atual\) usando a data das compras e dos PIX; se já existir, recalcula\.
            
        """
        await update.message.reply_text(help_text, parse_mode='MarkdownV2')

    async def url(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        entities = update.message.parse_entities([MessageEntity.URL, MessageEntity.TEXT_LINK])

        urls = [
            entity.url if entity.type == MessageEntity.TEXT_LINK else text
            for entity, text in entities.items()
        ]

        for url in urls:
            if 'portalsped.fazenda' in url:
                #await update.message.reply_text(f"Recebi o link do QRCode: {url}\nVou tentar extrair os dados da compra...")
                await self.receipt.read_url(update, url)
        #await update.message.reply_text(f"Found URLs: {', '.join(urls)}")

    
    def _log_user_interaction(self, update: Update):
        """Log user interactions"""
        user = update.effective_user
        if user:
            self.logger.info(f"User {user.username} ({user.id}) - Action")
    
    def run(self):
        """Start the bot"""
        self.logger.info("Starting bot...")
        self.application.run_polling()