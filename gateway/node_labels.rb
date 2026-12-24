# Some feeds ship client instructions as repeated dummy proxy entries.
# Match only duplicated VMess endpoints carrying the same client label pattern.
def client_notices(nodes)
  rows=nodes.select { |n| n['type']=='vmess' && n['uuid'] && n['name'].match?(/客户端|client download/i) }
  rows.group_by { |n| n.reject { |key,_| key=='name' } }.values
      .select { |list| list.length >= 3 }.flatten.map { |n| n['name'] }
end
