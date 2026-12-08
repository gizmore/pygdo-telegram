import tomlkit

from gdo.base.GDO_Module import GDO_Module
from gdo.base.GDT import GDT
from gdo.core.Connector import Connector
from gdo.core.GDO_Server import GDO_Server
from gdo.core.GDO_User import GDO_User
from gdo.core.GDT_Name import GDT_Name
from gdo.core.GDT_Secret import GDT_Secret
from gdo.core.GDT_UInt import GDT_UInt
from gdo.core.GDT_User import GDT_User
from gdo.telegram.connector.Telegram import Telegram


class module_telegram(GDO_Module):

    def gdo_module_config(self) -> list[GDT]:
        bot_name = ''
        username = ''
        apikey = ''
        try:
            path = self.file_path('secret.toml')
            with open(path, 'r') as file:
                toml = tomlkit.load(file)
                bot_name = str(toml['bot_name'])
                username = str(toml['bot_user'])
                apikey = str(toml['api_key'])
        except FileNotFoundError:
            pass
        return [
            GDT_User('telegram_bot'),
            GDT_Name('telegram_bot_name').initial(bot_name),
            GDT_Secret('telegram_user_name').initial(username),
            GDT_Secret('telegram_api_key').initial(apikey),
            GDT_UInt('telegram_image_max_bytes').initial('10485760').min(1024).max(20 * 1024 * 1024),
        ]

    def cfg_bot(self) -> GDO_User:
        return self.get_config_value('telegram_bot')

    def cfg_bot_displayname(self):
        return self.get_config_val('telegram_bot_name')

    def cfg_bot_user_name(self):
        return self.get_config_val('telegram_user_name')

    def cfg_api_key(self) -> str:
        return self.get_config_val('telegram_api_key')

    def cfg_image_max_bytes(self) -> int:
        return self.get_config_value('telegram_image_max_bytes')

    def gdo_init_gdts(self):
        Connector.register(Telegram, True)

    async def gdo_install(self):
        if not GDO_Server.get_by_connector('telegram'):
            GDO_Server.blank({
                'serv_name': 'Telegram',
                'serv_username': self.cfg_bot_user_name(),
                'serv_connector': 'telegram',
                'serv_trigger': '.',
            }).insert()
