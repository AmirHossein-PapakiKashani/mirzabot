"""ORM mappings for the active legacy tables.

Column names, widths, nullability and server defaults mirror ``db/tables/*.php`` plus
migrations 004, 013 and 016. These classes map in place; startup never creates or alters tables.
MySQL's historical integer display widths (INT(6), INT(255)) do not affect storage and are
represented by the matching integer type. Several legacy tables have no declared PK; mapper-only
identity columns below do not add database constraints.
"""

from sqlalchemy import ForeignKey, Index, text
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class User(Base):
    __tablename__ = "user"

    id: Mapped[str] = mapped_column(mysql.VARCHAR(500), primary_key=True)
    limit_usertest: Mapped[int] = mapped_column(mysql.INTEGER, nullable=False)
    roll_Status: Mapped[bool] = mapped_column(mysql.BOOLEAN, nullable=False)
    username: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    Processing_value: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    Processing_value_one: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    Processing_value_tow: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    Processing_value_four: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    step: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    description_blocking: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    number: Mapped[str] = mapped_column(mysql.VARCHAR(300), nullable=False)
    Balance: Mapped[int] = mapped_column(mysql.INTEGER, nullable=False)
    User_Status: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    pagenumber: Mapped[int] = mapped_column(mysql.INTEGER, nullable=False)
    message_count: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    last_message_time: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    agent: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    affiliatescount: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    affiliates: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    namecustom: Mapped[str] = mapped_column(mysql.VARCHAR(300), nullable=False)
    number_username: Mapped[str] = mapped_column(mysql.VARCHAR(300), nullable=False)
    register: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    verify: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    cardpayment: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    codeInvitation: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    pricediscount: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(100), nullable=True, server_default=text("'0'")
    )
    hide_mini_app_instruction: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(20), nullable=True, server_default=text("'0'")
    )
    maxbuyagent: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(100), nullable=True, server_default=text("'0'")
    )
    joinchannel: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(100), nullable=True, server_default=text("'0'")
    )
    checkstatus: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(50), nullable=True, server_default=text("'0'")
    )
    bottype: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    score: Mapped[int | None] = mapped_column(
        mysql.INTEGER, nullable=True, server_default=text("0")
    )
    limitchangeloc: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(50), nullable=True, server_default=text("'0'")
    )
    status_cron: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(20), nullable=True, server_default=text("'1'")
    )
    expire: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    token: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    lang: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(5), nullable=True, server_default=text("'fa'")
    )
    low_balance_alert_sent: Mapped[bool | None] = mapped_column(
        mysql.TINYINT(display_width=1), nullable=True
    )

    __table_args__ = (Index("idx_user_affiliates", "affiliates"),)


class Admin(Base):
    __tablename__ = "admin"

    id_admin: Mapped[str] = mapped_column(mysql.VARCHAR(500), primary_key=True)
    username: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)
    password: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)
    rule: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)


class Config(Base):
    __tablename__ = "config"

    scope: Mapped[str] = mapped_column(mysql.VARCHAR(20), primary_key=True)
    name: Mapped[str] = mapped_column(mysql.VARCHAR(191), primary_key=True)
    value: Mapped[str | None] = mapped_column(mysql.MEDIUMTEXT, nullable=True)


class Panel(Base):
    __tablename__ = "marzban_panel"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    code_panel: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    name_panel: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(255, collation="utf8mb4_bin"), nullable=True
    )
    status: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    url_panel: Mapped[str | None] = mapped_column(mysql.VARCHAR(2000), nullable=True)
    username_panel: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    password_panel: Mapped[str | None] = mapped_column(
        mysql.TEXT(collation="utf8mb4_bin"), nullable=True
    )
    agent: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    sublink: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    config: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    MethodUsername: Mapped[str | None] = mapped_column(mysql.VARCHAR(700), nullable=True)
    TestAccount: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    limit_panel: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    namecustom: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    Methodextend: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    conecton: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    linksubx: Mapped[str | None] = mapped_column(mysql.VARCHAR(1000), nullable=True)
    inboundid: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    type: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    inboundstatus: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    inbound_deactive: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    time_usertest: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    val_usertest: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    secret_code: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    priceChangeloc: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    priceextravolume: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    pricecustomvolume: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    pricecustomtime: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    priceextratime: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    mainvolume: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    maxvolume: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    maintime: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    maxtime: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    status_extend: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    datelogin: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    proxies: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    inbounds: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    subvip: Mapped[str | None] = mapped_column(mysql.VARCHAR(60), nullable=True)
    changeloc: Mapped[str | None] = mapped_column(mysql.VARCHAR(60), nullable=True)
    on_hold_test: Mapped[str] = mapped_column(mysql.VARCHAR(60), nullable=False)
    version_panel: Mapped[str] = mapped_column(mysql.VARCHAR(60), nullable=False)
    customvolume: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    hide_user: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    display_order: Mapped[int] = mapped_column(
        mysql.INTEGER, nullable=False, server_default=text("0")
    )

    __table_args__ = (
        Index("idx_panel_name", "name_panel", mysql_length={"name_panel": 150}),
        Index("idx_panel_code", "code_panel", mysql_length={"code_panel": 100}),
    )


class Product(Base):
    __tablename__ = "product"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    code_product: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    name_product: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(1000, collation="utf8mb4_bin"), nullable=True
    )
    price_product: Mapped[str | None] = mapped_column(mysql.VARCHAR(2000), nullable=True)
    Volume_constraint: Mapped[str | None] = mapped_column(mysql.VARCHAR(2000), nullable=True)
    Location: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    Service_time: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    agent: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    note: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    data_limit_reset: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    one_buy_status: Mapped[str] = mapped_column(mysql.VARCHAR(20), nullable=False)
    inbounds: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    proxies: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    category: Mapped[str | None] = mapped_column(mysql.VARCHAR(400), nullable=True)
    hide_panel: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    status_product: Mapped[str] = mapped_column(
        mysql.VARCHAR(20), nullable=False, server_default=text("'active'")
    )
    display_order: Mapped[int] = mapped_column(
        mysql.INTEGER, nullable=False, server_default=text("0")
    )
    limit_ip: Mapped[int] = mapped_column(mysql.INTEGER, nullable=False, server_default=text("0"))

    __table_args__ = (
        Index("idx_product_code", "code_product", mysql_length={"code_product": 50}),
        Index("idx_product_location", "Location", mysql_length={"Location": 100}),
    )


class Invoice(Base):
    __tablename__ = "invoice"

    id_invoice: Mapped[str] = mapped_column(mysql.VARCHAR(200), primary_key=True)
    id_user: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    username: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    Service_location: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    time_sell: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    name_product: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    price_product: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    Volume: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    Service_time: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    uuid: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    note: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    user_info: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    bottype: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    refral: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    time_cron: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    notifctions: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    Status: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    id_payment: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(20),
        ForeignKey("payment_report.id_order", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )
    payable_amount: Mapped[str | None] = mapped_column(mysql.VARCHAR(20), nullable=True)
    discount_code: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)

    __table_args__ = (
        Index("idx_invoice_id_user", "id_user", mysql_length={"id_user": 100}),
        Index("idx_invoice_username", "username", mysql_length={"username": 150}),
        Index("idx_invoice_status", "Status", mysql_length={"Status": 100}),
        Index("idx_invoice_location", "Service_location", mysql_length={"Service_location": 150}),
        Index("idx_invoice_id_payment", "id_payment"),
    )


class PaymentReport(Base):
    __tablename__ = "payment_report"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    id_user: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    id_order: Mapped[str | None] = mapped_column(mysql.VARCHAR(80), nullable=True)
    time: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    at_updated: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    price: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    dec_not_confirmed: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    Payment_Method: Mapped[str | None] = mapped_column(mysql.VARCHAR(400), nullable=True)
    payment_Status: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    bottype: Mapped[str | None] = mapped_column(mysql.VARCHAR(300), nullable=True)
    message_id: Mapped[int | None] = mapped_column(mysql.INTEGER, nullable=True)
    id_invoice: Mapped[str | None] = mapped_column(mysql.VARCHAR(1000), nullable=True)

    __table_args__ = (
        Index("idx_payreport_id_user", "id_user", mysql_length={"id_user": 100}),
        Index("idx_payreport_id_order", "id_order"),
        Index("idx_payreport_status", "payment_Status", mysql_length={"payment_Status": 100}),
    )


class ServiceOther(Base):
    __tablename__ = "service_other"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    id_user: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    username: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)
    value: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)
    time: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    price: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    type: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)
    status: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    output: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    payable_amount: Mapped[str | None] = mapped_column(mysql.VARCHAR(20), nullable=True)
    id_payment: Mapped[str | None] = mapped_column(
        mysql.VARCHAR(20),
        ForeignKey("payment_report.id_order", ondelete="SET NULL", onupdate="CASCADE"),
        nullable=True,
    )

    __table_args__ = (
        Index("idx_serviceother_username", "username", mysql_length={"username": 150}),
        Index("idx_serviceother_type", "type", mysql_length={"type": 100}),
        Index("idx_serviceother_id_payment", "id_payment"),
    )


class Discount(Base):
    __tablename__ = "discount"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    code: Mapped[str | None] = mapped_column(mysql.VARCHAR(2000), nullable=True)
    price: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    limituse: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    limitused: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)


class DiscountSell(Base):
    __tablename__ = "discountsell"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    codeDiscount: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)
    price: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    limitDiscount: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    agent: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    usefirst: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    useuser: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    code_product: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    code_panel: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    time: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    type: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    usedDiscount: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)


class GiftCodeConsumed(Base):
    __tablename__ = "giftcodeconsumed"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    code: Mapped[str | None] = mapped_column(mysql.VARCHAR(2000), nullable=True)
    id_user: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)


class Affiliate(Base):
    __tablename__ = "affiliates"

    description: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    status_commission: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    Discount: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    price_Discount: Mapped[str | None] = mapped_column(mysql.VARCHAR(200), nullable=True)
    porsant_one_buy: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)
    id_media: Mapped[str | None] = mapped_column(mysql.VARCHAR(300), nullable=True)

    # This legacy table declares no SQL PK. Mapper identity is not a DB constraint.
    __mapper_args__ = {
        "primary_key": [
            description,
            status_commission,
            Discount,
            price_Discount,
            porsant_one_buy,
            id_media,
        ]
    }


class CancelService(Base):
    __tablename__ = "cancel_service"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    id_user: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    username: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)
    description: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    status: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)


class CardNumber(Base):
    __tablename__ = "card_number"

    cardnumber: Mapped[str] = mapped_column(mysql.VARCHAR(500), primary_key=True)
    namecard: Mapped[str] = mapped_column(mysql.VARCHAR(1000), nullable=False)


class Channel(Base):
    __tablename__ = "channels"

    remark: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    linkjoin: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    link: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)

    # This legacy table declares no SQL PK. Mapper identity is not a DB constraint.
    __mapper_args__ = {"primary_key": [remark, linkjoin, link]}


class Category(Base):
    __tablename__ = "category"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    remark: Mapped[str] = mapped_column(mysql.VARCHAR(500, collation="utf8mb4_bin"), nullable=False)
    display_order: Mapped[int] = mapped_column(
        mysql.INTEGER, nullable=False, server_default=text("0")
    )


class HelpItem(Base):
    __tablename__ = "help"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    name_os: Mapped[str] = mapped_column(
        mysql.VARCHAR(500, collation="utf8mb4_bin"), nullable=False
    )
    Media_os: Mapped[str] = mapped_column(mysql.VARCHAR(5000), nullable=False)
    type_Media_os: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    category: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    Description_os: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)


class Department(Base):
    __tablename__ = "departman"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    idsupport: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    name_departman: Mapped[str] = mapped_column(mysql.VARCHAR(600), nullable=False)

    __table_args__ = (
        Index(
            "uniq_departman_entry",
            "idsupport",
            "name_departman",
            unique=True,
            mysql_length={"idsupport": 100, "name_departman": 150},
        ),
    )


class SupportMessage(Base):
    __tablename__ = "support_message"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    Tracking: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    idsupport: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    iduser: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    name_departman: Mapped[str] = mapped_column(mysql.VARCHAR(600), nullable=False)
    text: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    result: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    time: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    status: Mapped[str] = mapped_column(
        mysql.ENUM("Answered", "Pending", "Unseen", "Customerresponse", "close"), nullable=False
    )


class ManualSell(Base):
    __tablename__ = "manualsell"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    codepanel: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    codeproduct: Mapped[str] = mapped_column(mysql.VARCHAR(100), nullable=False)
    namerecord: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    username: Mapped[str | None] = mapped_column(mysql.VARCHAR(500), nullable=True)
    contentrecord: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    status: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)

    __table_args__ = (
        Index("idx_manualsell_codepanel", "codepanel", mysql_length={"codepanel": 100}),
    )


class RequestAgent(Base):
    __tablename__ = "requestagent"

    id: Mapped[str] = mapped_column(mysql.VARCHAR(500), primary_key=True)
    username: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    time: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    Description: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    status: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    type: Mapped[str] = mapped_column(mysql.VARCHAR(500), nullable=False)
    price: Mapped[str | None] = mapped_column(mysql.VARCHAR(100), nullable=True)


class ReagentReport(Base):
    __tablename__ = "reagent_report"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    user_id: Mapped[int] = mapped_column(mysql.BIGINT, nullable=False, unique=True)
    get_gift: Mapped[bool] = mapped_column(mysql.BOOLEAN, nullable=False)
    time: Mapped[str] = mapped_column(mysql.VARCHAR(50), nullable=False)
    reagent: Mapped[str] = mapped_column(mysql.VARCHAR(30), nullable=False)


class WheelList(Base):
    __tablename__ = "wheel_list"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    id_user: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    time: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    first_name: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    wheel_code: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    price: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)


class App(Base):
    __tablename__ = "app"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    name: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    link: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)


class LogApi(Base):
    __tablename__ = "logs_api"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    header: Mapped[dict | list | None] = mapped_column(mysql.JSON, nullable=True)
    data: Mapped[dict | list | None] = mapped_column(mysql.JSON, nullable=True)
    ip: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    time: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    actions: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)


class BotInstance(Base):
    __tablename__ = "botsaz"

    id: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), primary_key=True, autoincrement=True
    )
    id_user: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    bot_token: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    admin_ids: Mapped[str] = mapped_column(mysql.TEXT, nullable=False)
    username: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
    setting: Mapped[str | None] = mapped_column(mysql.TEXT, nullable=True)
    hide_panel: Mapped[dict | list] = mapped_column(mysql.JSON, nullable=False)
    webhook_secret: Mapped[str] = mapped_column(
        mysql.VARCHAR(200), nullable=False, server_default=text("''")
    )
    time: Mapped[str] = mapped_column(mysql.VARCHAR(200), nullable=False)
